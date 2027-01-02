"""optimize2: the problem interface, the backends against published optima, multi-objective hypervolume, sample efficiency, and a real generator (the spring) whose own
verify record must pass at the optimizer's answer. Deterministic (fixed seeds), no LLM, well under 120 s. The full 5-seed tables are tools/bench_optimize2.py ->
docs/benchmarks/optimize2.md. Run: PYTHONPATH=. python3 -m pytest tests/test_optimize2.py -q"""
import csv
import functools
import json
import math
import os

import pytest

from phlasma.cad import optimize2 as O
from phlasma.cad.optimize2_problems import PROBLEMS, SpringJudge, bnh_true_front
from phlasma.core.jobs import BadJob

HERE = os.path.dirname(os.path.abspath(__file__))


@functools.lru_cache(maxsize=None)                    # one run serves several tests
def run(name, method, budget, seed=0, n_jobs=1):
    p = PROBLEMS[name]
    return O.minimize_problem(p["fn"], p["vars"], n_obj=p.get("n_obj", 1), method=method, budget=budget, seed=seed, n_jobs=n_jobs)


def gap(doc, name):
    b = doc["best"]
    assert b is not None and b["feasible"], f"{name}: no feasible point"
    fs = PROBLEMS[name]["f_star"]
    return abs(b["objectives"][0] - fs) / abs(fs)


def test_published_optima_reproduce():
    # every published optimum (sources in optimize2_problems.PROBLEMS) evaluates to its published value at its published x*, and x* is feasible
    for name, p in PROBLEMS.items():
        if "x_star" not in p:
            continue
        r = p["fn"](p["x_star"])
        assert r["objectives"][0] == pytest.approx(p["f_star"], rel=5e-6), name
        assert max(list(r.get("constraints", [])) + [0.0]) <= 1e-5, name
    assert O.hypervolume([[1, 2, 3], [2, 1, 3], [3, 3, 1]], [4, 4, 4]) == pytest.approx(10.0)        # three boxes by hand: 6 + 6 - 4 + 3 - 1
    import numpy as np
    f1 = np.linspace(0, 1, 20001)
    assert O.hypervolume(np.c_[f1, 1 - np.sqrt(f1)], [11, 11]) == pytest.approx(PROBLEMS["zdt1"]["hv_star"], rel=1e-5)


def test_mixed_space_encodes_and_snaps():
    sp = O.Space([{"name": "n", "type": "int", "low": 1, "high": 99}, {"name": "w", "type": "cat", "choices": [0.5, 0.8, 1.2]},
                  {"name": "t", "low": 1.0, "high": 3.0, "step": 0.5}, {"name": "x", "low": 1e-3, "high": 1.0, "log": True}])
    p = {"n": 13, "w": 1.2, "t": 2.5, "x": 0.01}
    assert sp.decode(sp.encode(p)) == pytest.approx(p)
    assert sp.decode([0.0, 0.0, 0.0, 0.0]) == {"n": 1, "w": 0.5, "t": 1.0, "x": pytest.approx(1e-3)}
    assert sp.decode([1.0, 1.0, 1.0, 1.0]) == {"n": 99, "w": 1.2, "t": 3.0, "x": pytest.approx(1.0)}
    assert list(sp.bins) == [99, 3, 5, 0]
    g = O.rows_to_constraints([{"name": "a", "margin": 1.5, "required": 1.0, "ok": True}, {"name": "b", "margin": 2.0, "required": 2.5, "ok": False}], floor=1.2)
    assert g["a"] == pytest.approx((1.2 - 1.5) / 1.2) and g["b"] == pytest.approx((3.0 - 2.0) / 3.0)


def test_budget_counts_distinct_designs_and_cache_is_free():
    calls = []

    def f(p):
        calls.append(p)
        return {"objectives": [p["n"] ** 2]}
    sp = O.Space([{"name": "n", "type": "int", "low": -3, "high": 3}])
    ev = O.Evaluator(f, sp, 1, budget=5)
    recs = ev.batch([[0.01], [0.02], [0.99], [0.5]])           # the first two decode to the same integer
    assert len(calls) == 3 and recs[0] is recs[1] and len(ev.trace) == 3
    ev.batch([[0.3], [0.7], [0.15], [0.85]])
    assert len(ev.trace) == 5 and ev.exhausted()
    d = O.minimize_problem(f, sp, method="bo", budget=50, seed=0)
    assert d["evaluations"] <= 7 and d["best"]["params"]["n"] == 0          # 7 integers in the space: the search stops when nothing new is left


@pytest.mark.parametrize("name,method,budget,tol", [
    ("g06", "bo", 100, 0.01), ("pressure_vessel", "bo", 110, 0.01), ("branin", "bo", 40, 0.01), ("hartmann6", "bo", 80, 0.01)])
def test_constrained_and_bo_reach_published_optima(name, method, budget, tol):
    d = run(name, method, budget)
    assert d["evaluations"] <= budget
    assert gap(d, name) <= tol, (name, method, d["best"]["objectives"][0], PROBLEMS[name]["f_star"])


@pytest.mark.parametrize("name,tol", [("g06", 1e-4), ("g08", 1e-4), ("g09", 0.01), ("welded_beam", 0.01)])
def test_cmaes_median_of_five_seeds_reaches_published_optima(name, tol):
    # Judged as in docs/benchmarks/optimize2.md: budget 2000, median of 5 seeds. A single seed at 1000 evaluations
    # (the old test) sat on the 1 % line (g09 seeds 0-4: 0.13 to 1.6 %; welded beam up to 42 %), so floating-point
    # differences between CPUs flipped it: g09 seed 0 gave 2.1 % on the CI runner and 0.35 % locally. At 2000 the
    # median is 10x inside the limit (g09 0.09 %, welded beam 0.2 %, 21 Dec 2026).
    gaps = sorted(gap(run(name, "cmaes", 2000, seed=s), name) for s in range(5))
    assert gaps[2] <= tol, (name, gaps)


def test_bo_is_more_sample_efficient_than_the_de_baseline():
    # evaluations to come within 1 % of the published optimum (Branin 0.397887; pressure vessel 6059.714)
    def to1(d, name):
        fs = PROBLEMS[name]["f_star"]
        return next((i + 1 for i, v in enumerate(d["best_so_far"]) if v is not None and abs(v - fs) <= 0.01 * abs(fs)), math.inf)
    for name, budget in (("branin", 40), ("pressure_vessel", 110)):
        b, de = to1(run(name, "bo", budget), name), to1(run(name, "de", budget), name)
        assert b < de and b <= budget, (name, b, de)


def test_multi_objective_hypervolume_against_true_front():
    hv_bnh = O.hypervolume(bnh_true_front(), PROBLEMS["bnh"]["ref"])
    d = run("bnh", "nsga2", 2000)
    assert O.hypervolume([r["objectives"] for r in d["pareto"]], PROBLEMS["bnh"]["ref"]) >= 0.995 * hv_bnh
    d = run("bnh", "bo", 60)                                                   # ParEGO: 60 evaluations
    assert O.hypervolume([r["objectives"] for r in d["pareto"]], PROBLEMS["bnh"]["ref"]) >= 0.97 * hv_bnh
    d = run("zdt1", "nsga2", 20000)
    assert O.hypervolume([r["objectives"] for r in d["pareto"]], [11, 11]) >= 0.99 * PROBLEMS["zdt1"]["hv_star"]
    assert all(r["feasible"] for r in d["pareto"])


def test_seeded_rerun_is_identical_and_the_pool_gives_the_same_answer(tmp_path):
    a, b = run("g09", "cmaes", 300, seed=3), run("g09", "cmaes", 300, seed=3)
    assert [r["params"] for r in a["trace"]] == [r["params"] for r in b["trace"]]
    s, par = run("bnh", "nsga2", 120, seed=1), run("bnh", "nsga2", 120, seed=1, n_jobs=2)
    assert [r["objectives"] for r in s["trace"]] == [r["objectives"] for r in par["trace"]]
    files = O.write_outputs(s, str(tmp_path))
    rows = list(csv.DictReader(open(files["trace_csv"])))
    assert len(rows) == 120 and rows[0]["x1"] != "" and json.load(open(files["json"]))["evaluations"] == 120
    assert len(list(csv.DictReader(open(files["pareto_csv"])))) == len(s["pareto"])


def test_optional_backends_fail_clearly_or_run():
    try:
        import optuna  # noqa: F401
        d = run("branin", "tpe", 30)
        assert d["evaluations"] == 30
    except ImportError:
        with pytest.raises(BadJob, match="pip install optuna"):
            run("branin", "tpe", 30)
    with pytest.raises(BadJob, match="single-objective"):
        run("bnh", "cmaes", 30)
    assert O.choose("auto", 1, 4, 200) == "bo" and O.choose("auto", 1, 4, 2000) == "cmaes" and O.choose("auto", 2, 4, 2000) == "nsga2"


def test_spring_generator_optimum_passes_its_own_verify_record(tmp_path, monkeypatch):
    """optimize2 on the spring generator's own rows finds the spring of least wire. The generator fills the hole instead (a spring that is loose in its bore wanders), so it agrees once the hole is the size of that spring, and seals a passing record"""
    from phlasma.cad import spring as SP
    req = json.load(open(os.path.join(HERE, "..", "examples", "cad", "spring", "spring.req.json")))
    J = SpringJudge(req)
    d = O.minimize_problem(J, J.variables(), method="bo", budget=40, seed=0)
    b = d["best"]
    assert b["feasible"]
    wire, C = b["params"]["wire_mm"], 4 + 0.5 * b["params"]["index_step"]
    gen = SP.spring(dict(req), str(tmp_path / "gen"), lambda *a, **k: None)
    gs = json.load(open(gen["outputs"]["summary"]))
    assert gs["hole_play_mm"] < 0.06 * 20 < 20 - wire * (C + 1)                 # the lightest spring has over 6 mm of play in the 20 mm hole, the generator's about 1
    monkeypatch.setattr(SP, "WIRES", [wire])
    r = SP.spring(dict(req, name="opt", max_od_mm=round(wire * (C + 1) / (1 - SP.PLAY), 2)), str(tmp_path / "opt"), lambda *a, **k: None)
    s = json.load(open(r["outputs"]["summary"]))
    assert s["verified"] is True and s["record_status"] == "verified" and s["wire_mm"] == wire and C - 0.55 <= s["index"] <= C + 0.1          # the width is now set to give the asked force exactly, which moves the index by up to 0.04 more; within one step of the optimizer's: the generator first wants 1.1 times the stability it needs, which the lightest spring lacks
    # and a heavier wire the optimizer did not pick is not better: its volume is larger or it fails a row
    other = J({"wire_mm": 1.5, "index_step": b["params"]["index_step"]})
    assert other["objectives"][0] > b["objectives"][0] or max(other["constraints"].values()) > 0


def test_verb_runs_the_optimize_free_study_format(tmp_path):
    pytest.importorskip("OCP")
    from phlasma.cad import clamp as CL, verbs as VB
    assert "optimize2" in VB.VERBS
    design, man, study, _, _ = CL.build_jobs({"name": "c", "opening_mm": 50, "throat_mm": 30, "force_n": 1000, "hand_torque_nm": 3}, CL.pick_screw(1000, 3))
    json.dump(design, open(tmp_path / man["design"], "w"))
    json.dump(man, open(tmp_path / study["manifest"], "w"))
    r = VB.VERBS["optimize2"]({**study, "_dir": str(tmp_path), "method": "bo", "max_evaluations": 12}, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["checks"]["feasible_optimum"]["pass"]
    assert r["metrics"]["best"]["t"] == pytest.approx(12.0, abs=0.5)        # the plate-thickness lower bound is active, as optimize_free finds (a 12.05, t 12.0)
    for k in ("json", "trace_csv", "pareto_csv", "report"):
        assert os.path.exists(r["outputs"][k])
