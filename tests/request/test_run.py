"""request/run.py: outcomes, search, tightening, crash handling, diagnosis and files, against small stub stages (closed-form cantilever plate)."""
import copy
import json
import os

import pytest

from phlasma.core.jobs import BadJob
from phlasma.request import run as R

RHO, SY, E, L, F = 2.7e-3, 276.0, 68900.0, 60.0, 150.0


def spec(**kw):
    s = {"schema": "phlasma.request/1", "name": "plate", "text": "", "material": "6061_T6", "process": "cnc",
         "interfaces": [{"id": "wall", "role": "fixed", "kind": "bolt_pattern", "normal": "-x", "at": [0, 0, 0], "screw": "M5", "hole": "clearance", "count": 2, "layout": "line", "dx": 20, "dy": None},
                        {"id": "tip", "role": "load", "kind": "pad", "normal": "+z", "at": [60, 0, None], "w_mm": 10, "h_mm": 10}],
         "loads": [{"on": "tip", "force_n": [0, 0, -F]}], "size_mm": {}, "features": [], "limits": {"min_safety_factor": 2.0, "max_deflection_mm": 0.5}, "stated_dims": [], "keepouts": [],
         "assumed": [], "missing": [], "unsupported": []}
    s.update(kw)
    return s


def cand(cid="plate", lo=2, hi=20, **kw):
    return {"id": cid, "family": "plate", "why": "", "free": {"t": [lo, hi], "w": [30, 60]}, "walls": ["t"], "flat": {"normal": "z", "thickness": "t"}, "assumed": [], "interfaces": {},
            "design": {"params": {"t": 5, "w": 40}, "features": [{"id": "b", "type": "box", "min": [0, "-w/2", 0], "size": [L, "w", "t"]},
                                                                 {"id": "h", "type": "hole_at", "at": [10, 0, "t"], "axis": "-z", "d": 5.5, "through": True}]}, **kw}


def _rows(spec, t, w, k=1.0):
    sf = SY / (6 * F * L / (w * t ** 2)) / k
    d = F * L ** 3 * 4 / (E * w * t ** 3) * k
    lim = spec["limits"]
    rows = [{"name": "strength (main)", "value": sf, "limit": lim["min_safety_factor"], "op": ">=", "unit": "x"}, {"name": "deflection (main)", "value": d, "limit": lim["max_deflection_mm"], "op": "<=", "unit": "mm"}]
    m = RHO * L * w * t
    if lim.get("max_mass_g"):
        rows.append({"name": "mass", "value": m, "limit": lim["max_mass_g"], "op": "<=", "unit": "g"})
    for r in rows:
        r["margin"] = r["value"] / r["limit"] if r["op"] == ">=" else r["limit"] / r["value"]
        r.update(ok=r["margin"] >= 1, required=1.0, source="stated", method="closed form", assumes=None, plain=r["name"])
    return rows, m


def judge(spec, cand, params, level="coarse"):
    rows, m = _rows(spec, params["t"], params["w"])
    return {"rows": rows, "mass_g": m, "solid": object(), "objectives": [m]}


def judge_final_is_worse(spec, cand, params, level="coarse"):
    rows, m = _rows(spec, params["t"], params["w"], 1.3 if level == "final" else 1.0)
    return {"rows": rows, "mass_g": m, "solid": None}


def judge_dies(spec, cand, params, level="coarse"):
    if params["t"] > 10.5:                                         # the middle of the range and all above it: where the search looks first
        os._exit(11)                                              # what a segfault in the geometry kernel looks like from outside
    return judge(spec, cand, params, level)


def judge_raises(spec, cand, params, level="coarse"):
    raise ValueError("kernel said no")


def stages(j=judge, cands=None, s=None, **kw):
    return {"parse": lambda text: {"verb": "make", "module": "cad", "job": {"spec": s or spec(text=text)}, "assumed": [], "missing": [], "refused": None}, "validate": lambda x: x,
            "ground": lambda a, b: {"unused_numbers": []}, "candidates": lambda sp: copy.deepcopy(cands if cands is not None else [cand()]), "why_none": lambda sp: "no family matches", "judge": j, **kw}


def log(*a, **k):
    pass


def go(tmp, job=None, isolate=False, budget=None, **st):
    try:
        R.make(job or {"text": "a plate"}, str(tmp), log, stages=stages(**st), isolate=isolate, budget=budget)
    except BadJob as e:
        d = json.load(open(tmp / "make.json"))
        assert d["status"] == "refused" and d["reason"] == str(e)
        return d
    return json.load(open(tmp / "make.json"))


@pytest.fixture
def nofiles(monkeypatch):
    """skip the CAD exports where a test is about the search"""
    from phlasma.request import files
    monkeypatch.setattr(files, "write_all", lambda *a, **k: ({"step": "x.step"}, {"rows": [], "record_ok": True, "record_why": ""}))


def brute(k=1.0):
    """the lightest of every design on the search's own grid: whole millimetres"""
    ok = []
    for i in range(19):
        for j in range(31):
            t, w = 2 + i, 30 + j
            rows, m = _rows(spec(), t, w, k)
            if all(r["ok"] for r in rows):
                ok.append(m)
    return min(ok)


def test_the_lightest_grid_design_is_found_and_repeats(tmp_path, nofiles):
    a, b = go(tmp_path / "a"), go(tmp_path / "b")
    assert a["status"] == "verified" and a["verified"]
    assert a["mass_g"] <= 1.02 * brute()
    assert a["params"] == b["params"] and a["judge_calls"]["coarse"] == b["judge_calls"]["coarse"]
    assert all(abs(v - round(v)) < 1e-9 for v in a["params"].values())
    assert a["judge_calls"]["coarse"] <= R.BUDGET


def test_a_laser_part_gets_a_stock_thickness(tmp_path, nofiles):
    d = go(tmp_path, s=spec(process="laser"))
    assert d["status"] == "verified" and d["params"]["t"] in R.stock_mm("6061_T6")[0]
    assert any("stock" in a["why"] for a in d["assumed"])


def test_final_judge_harsher_than_coarse_raises_the_need(tmp_path, nofiles):
    d = go(tmp_path, j=judge_final_is_worse)
    assert d["status"] == "verified" and all(r["ok"] for r in d["rows"])
    assert d["judge_calls"]["final"] >= 2 and d["mass_g"] <= 1.06 * brute(1.3)


def test_the_lightest_topology_wins_and_the_others_say_why(tmp_path, nofiles):
    d = go(tmp_path, cands=[cand("thick", 12, 20), cand("thin", 2, 20), cand("weak", 2, 3)])
    assert d["winner"] == "thin"
    why = {c["id"]: c["why_lost"] for c in d["candidates"]}
    assert why["thin"] is None and ("heavier" in why["thick"] or "against" in why["thick"]) and "misses" in why["weak"]


def test_a_crash_of_the_worker_costs_one_design(tmp_path, nofiles):
    d = go(tmp_path, j=judge_dies, isolate=True, budget=14)
    assert d["status"] == "verified" and d["params"]["t"] <= 10.5
    assert d["candidates"][0]["errors"] >= 1


def test_a_judge_that_always_raises_is_a_failure_not_a_pass(tmp_path, nofiles):
    d = go(tmp_path, j=judge_raises)
    assert d["status"] == "failed" and "kernel said no" in d["reason"] and not d["files"].get("step")


@pytest.mark.parametrize("bad", [{"rows": [], "mass_g": 1.0}, {"rows": [{"name": "a", "margin": 2.0, "value": 1, "limit": 1}], "mass_g": 5.0}, {"rows": [{"name": "a", "ok": True, "margin": 2.0}], "mass_g": float("nan")}])
def test_an_empty_or_unclear_judgement_is_never_a_pass(tmp_path, nofiles, bad):
    assert go(tmp_path, j=lambda *a, **k: copy.deepcopy(bad))["status"] == "failed"


def test_a_row_the_final_judge_did_not_repeat_is_not_a_pass(tmp_path, nofiles):
    def j(s, c, p, level="coarse"):
        r = judge(s, c, p)
        return {**r, "rows": r["rows"][:1]} if level == "final" else r
    d = go(tmp_path, j=j)
    assert d["status"] == "failed" and "not by the final judge" in d["reason"]


def test_failure_names_the_row_the_best_value_and_a_judged_relaxation(tmp_path, nofiles):
    s = spec(limits={"min_safety_factor": 2.0, "max_deflection_mm": 0.5, "max_mass_g": 20.0})
    d = go(tmp_path, s=s)
    assert d["status"] == "failed" and d["diagnosis"]["blocking"]["name"] in ("mass", "deflection (main)", "strength (main)")
    fix = {r["change"]: r for r in d["diagnosis"]["would_pass_with"]}
    assert "max_mass_g" in fix
    r = fix["max_mass_g"]
    rows, m = _rows({"limits": {**s["limits"], "max_mass_g": r["to"]}}, r["params"]["t"], r["params"]["w"])
    assert all(w["ok"] for w in rows) and r["to"] <= 1.06 * brute()
    assert d["diagnosis"]["best_value"] == pytest.approx(r["mass_g"]) or d["diagnosis"]["blocking"]["name"] != "mass"
    assert "**NO**" in open(tmp_path / "report.md").read()


def test_refusals(tmp_path, nofiles):
    assert "no family" in go(tmp_path / "a", cands=[])["reason"]
    assert "how big" in go(tmp_path / "b", s=spec(missing=[{"key": "size", "question": "how big"}]))["reason"]
    assert "a spring" in go(tmp_path / "c", s=spec(unsupported=["a spring"]))["reason"]
    assert "37" in go(tmp_path / "d", ground=lambda a, b: {"unused_numbers": [37]}, s=spec(text="37"))["reason"]
    assert "needs 'text'" in go(tmp_path / "e", job={"spec": None})["reason"]


@pytest.mark.parametrize("kw, word", [
    ({"size_mm": {"y": {"max": 20}}}, "wall"), ({"size_mm": {"x": {"max": 50}}}, "span"), ({"size_mm": {"z": {"min": 20, "max": 10}}}, "at least 20"),
    ({"limits": {"min_wall_mm": 3}, "stated_dims": [{"what": "wall_thickness", "value": 2, "of": None}]}, "under the stated minimum"), ({"keepouts": [{"min": [-1, -1, -1], "max": [1, 1, 1], "why": ""}]}, "keep-out")])
def test_contradictions_are_found_before_any_search(tmp_path, kw, word):
    d = go(tmp_path, s=spec(**kw), j=judge_raises)
    assert d["status"] == "refused" and word in d["reason"] and "contradicts" in d["reason"]


def test_consistent_specs_raise_no_contradiction():
    assert R.contradictions(spec(size_mm={"x": {"max": 80}, "y": {"max": 40}, "z": {"eq": 30}})) == []


def test_a_request_an_existing_generator_covers_is_routed(tmp_path):
    def parse(text):
        return {"verb": "shaft_key", "module": "cad", "job": {"name": "k", "shaft_diameter_mm": 20, "torque_nm": 20, "hub_length_mm": 40}, "assumed": [], "missing": [], "refused": None}
    d = go(tmp_path, parse=parse)
    assert d["status"] == "verified" and d["generator"] == "shaft_key" and d["rows"] and os.path.exists(d["files"]["record"]) and os.path.exists(d["files"]["step"])


def test_files_are_written_reopened_and_sealed(tmp_path):
    from phlasma.assure import verify as V
    from phlasma.cad.buildable import dxf_outline
    d = go(tmp_path, s=spec(process="laser", text="a plate"))
    assert d["status"] == "verified", d["reason"]
    for k in ("step", "stl", "glb", "dxf", "drawing_svg", "drawing_dxf", "record", "report"):
        assert os.path.getsize(d["files"][k]) > 100, k
    poly = dxf_outline(d["files"]["dxf"])
    assert len(poly.interiors) == 1 and abs(poly.area - (L * d["params"]["w"] - 23.76)) < 1.0
    assert V.accepted(V.verify(V.load(d["files"]["record"]), base=str(tmp_path / "record"), rerun=True))
    assert all(r["ok"] for r in d["rows"]) and any("STEP" in r["name"] for r in d["rows"])


def test_a_named_shape_is_kept_even_when_another_family_is_lighter(tmp_path, nofiles):
    cs = [{**cand("hook", 2, 20), "family": "peg"}, {**cand("ell", 12, 20), "family": "angle"}]
    d = go(tmp_path / "a", cands=cs, s=spec(text="an L bracket"))
    assert d["winner"] == "ell" and any(c["id"] == "hook" and "L bracket" in c["why_lost"] for c in d["candidates"])
    assert go(tmp_path / "b", cands=cs, s=spec(text="a bracket"))["winner"] == "hook"


# ---------------------------------------------------------------- round 2: outside readings

FACTS = {"schema": "phlasma.facts/1", "facts": [{"fact": "thickness", "mm_min": 9, "mm_max": 30, "quote": "at least 9 mm thick"}], "contradictions": [], "vague": [], "not_one_part": None}


def fact_rows(result, facts, spec, cand, params, level):
    t = result["t"]
    return [{"name": "fact: thickness", "value": t, "limit": 9.0, "op": ">=", "unit": "mm", "ok": t >= 9, "margin": t / 9, "required": 1.0, "plain": "thickness", "quote": "at least 9 mm thick"}]


def read(answer, text, facts):
    """stands in for llm_spec.accept"""
    if not isinstance(answer, dict):
        return {"refused": "not one JSON object", "feedback": ["not one JSON object"], "feedback_facts": []}
    own = facts and (facts["not_one_part"] or facts["contradictions"] or facts["vague"])
    return {"refused": str(own), "feedback": [], "feedback_facts": []} if own else {"refused": None, "job": {"spec": answer, **({"facts": facts} if facts else {})}}


def judge_t(spec, cand, params, level="coarse"):
    return {**judge(spec, cand, params, level), "t": params["t"]}


def two(tmp, facts=FACTS, s=None, **st):
    return go(tmp, job={"text": "a plate", "spec": s or spec(), "facts": copy.deepcopy(facts), **st.pop("job", {})}, j=judge_t, read=read, facts=fact_rows, **st)


def test_facts_are_rows_the_search_has_to_meet(tmp_path, nofiles):
    d = two(tmp_path)
    assert d["status"] == "verified" and d["params"]["t"] >= 9 and [r for r in d["rows"] if r["source"] == "fact"]
    assert d["readings"] == {"spec": "outside", "facts": True} and d["feedback"] == []


def test_a_disagreement_between_the_readings_fails_and_names_both(tmp_path, nofiles):
    d = two(tmp_path, cands=[cand(lo=5, hi=8)])
    assert d["status"] == "failed" and any("separate reading" in x and "at least 9 mm thick" in x for x in d["feedback"])
    assert d["feedback_facts"] and not any("plate" in x or "needs" in x for x in d["feedback_facts"])          # the facts reader learns nothing of the spec


def test_facts_that_nothing_checked_are_not_a_pass(tmp_path, nofiles):
    d = go(tmp_path, job={"text": "a plate", "spec": spec(), "facts": FACTS}, j=judge_t, read=read, facts=lambda *a: [])
    assert d["status"] == "failed" and "not checked" in d["reason"]


@pytest.mark.parametrize("key, val", [("contradictions", ["bore larger than the outside"]), ("vague", ["no size"]), ("not_one_part", "a gearbox")])
def test_a_reading_that_says_no_part_refuses_without_a_retry(tmp_path, key, val):
    d = two(tmp_path, facts={**FACTS, key: val})
    assert d["status"] == "refused" and (val if isinstance(val, str) else val[0]) in d["reason"] and not d["feedback"]


def test_a_bad_answer_gets_feedback_and_a_fourth_try_is_refused(tmp_path):
    assert go(tmp_path / "a", job={"text": "a plate", "spec": "sorry, I cannot"}, read=read)["feedback"]
    d = two(tmp_path / "b", job={"try": 4})
    assert d["status"] == "refused" and "at most 3" in d["reason"] and not d["feedback"]


def test_a_part_with_nothing_free_is_judged_once(tmp_path, nofiles):
    c = cand()
    c["free"], c["design"]["params"]["t"] = {}, 10
    fixed = {**c, "free": {"t": [10, 10], "w": [40, 40]}}
    d = go(tmp_path, cands=[fixed], mass=lambda s, c, p: 1.0)
    assert d["status"] == "verified" and d["judge_calls"]["coarse"] == 0 and d["judge_calls"]["final"] == 1
    d = go(tmp_path / "b", cands=[{**c, "free": {"t": [2, 2], "w": [40, 40]}}], mass=lambda s, c, p: 1.0)
    assert d["status"] == "failed" and d["judge_calls"]["coarse"] <= 3 and d["rows"] and d["diagnosis"]["blocking"]


def test_expressions_do_not_upset_the_contradiction_check():
    s = spec(size_mm={"x": {"eq": "L"}})
    s["interfaces"][0]["at"] = ["L/2", 0, "t"]
    s["interfaces"].append({"id": "r", "kind": "region", "role": "fixed", "min": [0, 0, 0], "max": ["L", 1, 1]})
    assert R.contradictions(s) == []


def test_threads_and_profiles_are_found_from_the_design():
    from phlasma.request import files as F
    c = {"design": {"params": {"n": 3, "deep": "4*n"}, "features": [{"id": "h", "type": "hole_at", "d": 4.2, "thread": "M5", "depth": "deep"}, {"id": "p", "type": "pattern_rect", "of": "h", "nu": "n", "nv": 2}]}}
    assert F.threads(c, {"n": 4}) == [{"thread": "M5", "d": 4.2, "count": 8, "depth": 16.0}]
    from build123d import Box, Cylinder
    assert F.profile_axis(Box(40, 30, 4) - Cylinder(3, 10)) == "z" and F.profile_axis(Box(4, 30, 40)) == "x"
    assert F.profile_axis(Box(40, 30, 4) - Box(10, 10, 2, align=None)) is None


def test_runner_reads_answers_and_writes_the_retry(tmp_path):
    """tools/score_requests.py --reads against a stand-in phlasma that verifies nothing until the answer says so"""
    import subprocess
    import sys
    src = tmp_path / "src" / "phlasma"
    (src / "request").mkdir(parents=True)
    (src / "__init__.py").write_text("")
    (src / "request" / "__init__.py").write_text("")
    (src / "request" / "llm_spec.py").write_text("prompt_spec = lambda t: 'SPEC PROMPT ' + t\nprompt_facts = lambda t: 'FACTS PROMPT ' + t\nprompt_retry = lambda t, a, f, k: prompt_spec(t) + a + str(f) + k\n")
    (src / "__main__.py").write_text("import json, sys\nj = json.load(open(sys.argv[-1]))\njson.dump({'status': 'refused', 'reason': 'x', 'seen': j, 'feedback': ['too thin'], 'feedback_facts': []}, open(sys.argv[2] + '/make.json', 'w'))\n")
    req, reads, out = tmp_path / "r.json", tmp_path / "reads", tmp_path / "out"
    req.write_text(json.dumps([{"id": "a1", "text": "a thing", "expect": "refuse", "facts": []}]))
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def call(*a):
        r = subprocess.run([sys.executable, os.path.join(root, "tools", "score_requests.py"), str(req), "--src", str(tmp_path / "src"), *a], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    call("--prompts", str(reads))
    assert (reads / "a1" / "prompt_facts.md").read_text() == "FACTS PROMPT a thing"
    (reads / "a1" / "spec.json").write_text('Here it is:\n```json\n{"name": "p"}\n```')
    (reads / "a1" / "facts.json").write_text('{"facts": []}')
    call("--reads", str(reads), "--out", str(out))
    job = json.loads((out / "a1" / "job.json").read_text())
    assert job == {"text": "a thing", "spec": {"name": "p"}, "facts": {"facts": []}, "try": 1}
    retry = (reads / "a1" / "retry_spec.md").read_text()
    assert "SPEC PROMPT a thing" in retry and "too thin" in retry and "Here it is" in retry and not (reads / "a1" / "retry_facts.md").exists()
    (reads / "a1" / "spec.2.json").write_text('{"name": "q"}')
    call("--reads", str(reads), "--out", str(out))
    assert json.loads((out / "a1" / "job.json").read_text())["try"] == 2 and (out / "a1.try1" / "make.json").exists()


def boxed(t_free, hole_to_edge=10.0):
    return {"id": "described", "family": "described", "why": "", "process": None, "flat": False, "walls": [], "interfaces": {}, "free": {"t": t_free}, "assumed": [], "design": {"params": {"t": t_free[0]}, "features": []}}


def test_a_row_no_free_value_moves_ends_the_search_early():
    calls = []

    def judge(spec, cand, params, level="coarse"):
        calls.append(params["t"])
        rows = [{"name": "edge distance", "value": 1.11, "limit": 1.2, "op": ">=", "unit": "x d", "ok": False, "margin": 0.925, "source": "rule"},
                {"name": "strength", "value": params["t"], "limit": 2.0, "op": ">=", "unit": "x", "ok": True, "margin": params["t"] / 2, "source": "assumed"}]
        return {"rows": rows, "mass_g": params["t"]}
    t = R.Topology(boxed([4, 24]), {"material": "6061_T6", "solid": [1]}, R.Judge(judge, lambda *a, **k: None, isolate=False), None)
    t.screen()
    t.search(40, 0)
    assert t.fast == ["edge distance"] and len(calls) <= 5 and "whatever the free dimensions" in t.why


def test_positions_given_as_expressions_reach_the_judge_as_numbers():
    spec = {"dims": {"t": {"free": [4, 20], "why": "x"}, "p": {"value": 30, "why": "x"}}, "interfaces": [{"id": "a", "kind": "pad", "normal": "+z", "at": ["p/2", 0, "t"], "w_mm": "p", "quote": "p"}]}
    got = R.in_numbers(spec, {"t": 7})["interfaces"][0]
    assert got["at"] == [15, 0, 7] and got["w_mm"] == 30 and got["quote"] == "p"


# ---------------------------------------------------------------- round 3

def test_the_mesh_of_a_gear_is_closed(tmp_path):
    from phlasma.cad import features as FT
    from phlasma.request import files as FL
    s = FT.build({"params": {}, "features": [{"id": "g", "type": "gear", "at": [0, 0, 0], "axis": "+z", "module": 2, "teeth": 24, "face": 12},
                                             {"id": "b", "type": "hole_at", "at": [0, 0, 12], "axis": "-z", "d": 10, "through": True}]})["solid"]
    m = FL.mesh_files(s, str(tmp_path / "g.stl"), str(tmp_path / "g.glb"), "A36")
    assert m.is_watertight and abs(m.volume / s.volume - 1) < FL.STL_TOL


@pytest.mark.parametrize("text, key, open_", [
    ("a 10 mm steel bar", "A36", True), ("Steel, powder coated after", "A36", True), ("aluminium link", "6061_T6", True), ("Steel or brass.", "A36", True), ("mild steel tab", "A36", True),
    ("S355 or similar steel", "S355", False), ("1045 steel bar", "A36", False), ("EN8 steel", "A36", False), ("steel grade 50", "A36", False), ("spring steel", "A36", False), ("6061 aluminium", "6061_T6", False),
    ("galvanised steel", "galvanised_CS", False), ("aluminium 6082", "6061_T6", False), ("stainless", "304_annealed", False), ("something strong", "A36", False)])
def test_the_grade_is_ours_only_when_the_request_names_none(text, key, open_):
    assert bool(R.open_grades({"text": text, "material": key, "loads": [{}]})) is open_
    assert R.open_grades({"text": text, "material": key, "loads": []}) == []


def judge_by_grade(spec, cand, params, level="coarse"):
    from phlasma.request.matdb import MATERIALS
    f = MATERIALS[spec["material"]]["sy"] / 150.0
    rows = [{"name": "strength (main)", "value": f, "limit": 2.0, "op": ">=", "unit": "x", "ok": f >= 2, "margin": f / 2, "required": 1.0, "source": "assumed", "method": "", "plain": "", "assumes": None},
            {"name": "edge", "value": 1.1, "limit": 1.2, "op": ">=", "unit": "x d", "ok": True, "margin": 1.0, "required": 1.0, "source": "rule", "method": "", "plain": "", "assumes": None, "warning": "edge: 1.1 against 1.2"}]
    return {"rows": rows, "mass_g": 10 * params["t"] * params["w"], "solid": object()}


def test_the_first_common_grade_that_passes_is_used_and_said(tmp_path, nofiles):
    d = go(tmp_path / "a", j=judge_by_grade, s=spec(text="a steel plate", material="A36"))
    assert d["status"] == "verified" and d["spec"]["material"] == "S355" and [g["material"] for g in d["grades"]] == ["A36", "S355"]
    a = next(a for a in d["assumed"] if a["key"] == "material")
    assert a["value"] == "S355" and "names no grade" in a["why"] and "345" in a["why"]
    assert d["warnings"] == ["edge: 1.1 against 1.2"] and "**Warnings.**" in (tmp_path / "a" / "report.md").read_text() and "yes, warning" in (tmp_path / "a" / "report.md").read_text()
    n = go(tmp_path / "b", j=judge_by_grade, s=spec(text="an A36 steel plate", material="A36"), relax=False)
    assert n["status"] == "failed" and not n.get("grades") and n["spec"]["material"] == "A36"


def test_unmeasured_facts_stand_in_the_report():
    from phlasma.request.report import report
    t = report({"status": "verified", "label": "x", "winner": "w", "mass_g": 1, "files": {}, "unmeasured": [{"quote": "rim roughly 10 mm wide", "why": "no kind of fact says this"}]})
    assert "**Not checked.**" in t and '"rim roughly 10 mm wide": no kind of fact says this' in t


def test_a_fact_out_of_reach_ends_the_search():
    """the length is 20 + t + w at the least 52, whatever the ends; the fact wants 40. One it can reach goes on"""
    def rows(v, want):
        e = abs(v - want)
        return [{"name": "fact 1 size", "value": e, "limit": 0.1, "op": "<=", "unit": "mm", "ok": e <= 0.1, "margin": min(1.0, 0.1 / max(e, 1e-9)), "source": "fact"}]
    for want, reach in ((40, False), (52, True)):
        size = lambda p: 20 + p["t"] + p["w"]
        j = R.Judge(lambda s, c, p, level="coarse": {"rows": rows(size(p), want), "mass_g": 1.0}, lambda *a, **k: None, isolate=False, facts=None, quick=lambda f, s, c, p: rows(size(p), want))
        t = R.Topology(cand(), spec(), j, None)
        t.screen()
        j.facts = {"facts": [1]}
        t.best()["rows"][0]["source"] = "fact"
        assert (t.out_of_reach() == []) is reach


def test_the_facts_reader_learns_nothing_of_the_other_reading():
    row = {"name": "fact 1 size: overall length", "value": 13.0, "limit": 0.1, "op": "<=", "unit": "mm", "ok": False, "source": "fact", "method": "measured 470.2 for 457.2 mm", "quote": "18 inches", "fact_plain": "size: mm 457.2"}
    doc = {"reason": "x", "rows": [row], "spec": {"dims": {"secret_dim": {"free": [1, 9]}}, "material": "C45"}, "diagnosis": {"candidate": "described"}, "candidates": []}
    s, f = R.feedback(doc)
    assert any("470.2" in x for x in s)
    assert len(f) == 1 and "18 inches" in f[0] and not any(w in f[0] for w in ("470", "13", "secret_dim", "C45", "described", "size_mm"))


def test_a_load_onto_the_ground_behind_the_bolts_is_said():
    s = lambda f, n="-z", backed=True: {"interfaces": [{"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": n, "backed": backed}], "loads": [{"on": "p", "force_n": f}]}
    assert "stands clear on its bolts" in R._on_ground(s([0, 0, -490]))[0]
    assert R._on_ground(s([0, 0, 490])) == [] and R._on_ground(s([0, 0, -490], "-y")) == []      # a pull off the ceiling, a shelf on a wall
    assert R._on_ground(s([0, 0, -490], backed=None)) == [] and R._on_ground(s([0, 0, -490], backed=False)) == []        # the judge counted on no ground there, and says so itself


def test_the_process_said_is_the_one_judged():
    d = {"assumed": [{"key": "process", "value": "cnc", "why": "none named"}]}
    R._made_by(d, {"detail": {"process": "laser", "process_notes": ["keyway is broached"]}})
    assert d["assumed"][0]["value"] == "laser" and "cnc" in d["assumed"][0]["why"] and d["assumed"][1]["value"] == "keyway is broached"


def test_a_design_an_earlier_run_proved_is_found_again(tmp_path, nofiles):
    """a change that run offered has to hold when it is chosen, however few designs the new search may judge"""
    known = {"candidate": "plate", "params": go(tmp_path / "a")["params"]}
    say = lambda *a, **k: None
    J = R.Judge(judge, say, isolate=False)
    tops = R.search_all(spec(), [cand()], J, say, 1, 0, start=[known, {"candidate": "plate", "params": {"t": 999}}])
    assert tops[0].known[0]["params"] == known["params"] and len(tops[0].known) == 1 and R.finalists(tops, J, say)[1]["params"] == known["params"]
