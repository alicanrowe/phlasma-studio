"""Regression: re-run the flagship designs end to end on every pull request and compare the numbers that matter with the recorded baselines (tests/regression/baselines.json).
Cases: Stinger r14 (phlasma verify, 22 rows), the C-clamp, the honing guide, the two-axis stage. The K mold needs the rev e STL set (a private repository), so on CI
it is reported as NOT RUN, never as passed; set PHLASMA_KMOLD to that repository to run it. Its numbers and its open gates are in tests/regression/k_mold.json.
A design with faults that are found but not fixed yet is listed in tests/regression/known_faults.json with its exact failing rows and numbers. It is reported as an expected
failure, never as passed; any other failing row, any other number, or a fixed fault still listed there is an ordinary failure. The baseline stays what the design must return to.
Update a baseline on purpose with:  python tests/test_regression.py --update   and say why in the pull request."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BASE = os.path.join(HERE, "regression", "baselines.json")
FAULTS = os.path.join(HERE, "regression", "known_faults.json")
NOP = lambda *a, **k: None


def _need():
    for m in ("OCP", "skfem", "pyamg", "scipy", "shapely", "manifold3d"):
        pytest.importorskip(m)


def failed_rows(tmp):
    """text of every row that is not verified in the sealed record a case left behind"""
    with open(os.path.join(tmp, "st", "seal", "sealed_record.json")) as f:
        return sorted(r["text"] for r in json.load(f)["requirements"] if r["status"] == "failed")


def run_stinger(tmp):
    from phlasma.cad import verify as V
    d = os.path.join(ROOT, "examples", "mech", "stinger_r14")
    man = json.load(open(os.path.join(d, "stinger_r14.verify.json")))
    man["_dir"] = d
    r = V.verify(man, os.path.join(tmp, "st"), NOP)
    drives = {x["name"]: round(x["margin"], 2) for x in json.load(open(os.path.join(tmp, "st", "work", "drives.json")))}
    rec = json.load(open(r["outputs"]["sealed_record"]))
    return {"all_rows_verified": bool(r["checks"]["no_requirement_failed"]["pass"] and r["checks"]["sealed_and_accepted"]["pass"]), "drive_margins": drives,
            "maintenance_items": sorted(m["item"].split(":")[0] for m in json.load(open(os.path.join(tmp, "st", "maintenance.json"))))}


def run_clamp(tmp):
    from phlasma.cad import clamp as CL
    req = json.load(open(os.path.join(ROOT, "examples", "cad", "clamp", "clamp.req.json")))
    r = CL.clamp(req, os.path.join(tmp, "cl"), NOP)
    return {"verified": bool(r["checks"]["clamp_verified"]["pass"]), "screw": r["metrics"]["screw"], "a_mm": r["metrics"]["a_mm"], "t_mm": r["metrics"]["t_mm"], "mass_kg": round(r["metrics"]["mass_kg"], 3)}


def run_guide(tmp):
    from phlasma.cad import honing_guide as HG
    d = os.path.join(ROOT, "examples", "cad", "honing_guide")
    req = json.load(open(os.path.join(d, "guide.req.json")))
    req["reference_fit"] = os.path.join(d, "ln_fit.json")
    r = HG.honing_guide(req, os.path.join(tmp, "hg"), NOP)
    return {"verified": bool(r["checks"]["guide_verified"]["pass"]), "max_abs_error_deg": round(r["metrics"]["max_abs_error_deg"], 2), "max_difference_to_published_deg": round(r["metrics"]["max_difference_to_published_deg"], 2)}


def run_stage(tmp):
    from phlasma.cad import stage as ST
    req = json.load(open(os.path.join(ROOT, "examples", "cad", "stage", "stage.req.json")))
    r = ST.stage(req, os.path.join(tmp, "sg"), NOP)
    s = json.load(open(os.path.join(tmp, "sg", "stage.json")))
    return {"verified": bool(r["checks"]["stage_verified"]["pass"]), "x": [s["chosen"]["x"]["motor"], s["chosen"]["x"]["lead_mm"], round(s["chosen"]["x"]["margin"], 1)],
            "y": [s["chosen"]["y"]["motor"], s["chosen"]["y"]["lead_mm"], round(s["chosen"]["y"]["margin"], 1)]}


CASES = {"stinger_r14": run_stinger, "clamp": run_clamp, "honing_guide": run_guide, "xy_stage": run_stage}


def _close(a, b, tol=0.03):
    if isinstance(a, dict):
        return set(a) == set(b) and all(_close(a[k], b[k], tol) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_close(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= tol * max(abs(b), 1.0)
    return a == b


@pytest.mark.parametrize("case", sorted(CASES))
def test_flagship_design_still_verifies_with_the_recorded_numbers(case, tmp_path):
    _need()
    got = CASES[case](str(tmp_path))
    want = json.load(open(BASE))[case]
    known = json.load(open(FAULTS)).get(case)
    if known:
        assert not _close(got, want), f"{case} meets its baseline again: delete it from {FAULTS}"
        assert failed_rows(str(tmp_path)) == sorted(known["failed_rows"]), f"{case}: the failing rows are not the listed ones"
        assert _close(got, known["numbers"]), f"{case} moved:\n got  {json.dumps(got)}\n known {json.dumps(known['numbers'])}"
        pytest.xfail(f"{case} has {len(known['failed_rows'])} known design faults: " + "; ".join(known["failed_rows"].values()))
    assert _close(got, want), f"{case} moved:\n got  {json.dumps(got)}\n want {json.dumps(want)}"


KBASE = os.path.join(HERE, "regression", "k_mold.json")


def kmold_dir():
    """the K mold rev e folder (k_mold_reve.job.json, stl/, reports/) of the private design repository, from PHLASMA_KMOLD: that folder or the repository itself"""
    d = os.environ.get("PHLASMA_KMOLD") or ""
    for p in (d, os.path.join(d, "examples", "k-concrete-vessels", "rev-e")):
        if d and os.path.isfile(os.path.join(p, "k_mold_reve.job.json")):
            return p
    assert not d, f"PHLASMA_KMOLD={d} holds no k_mold_reve.job.json: point it to the design repository, or to its rev-e folder"


def run_kmold(d, tmp):
    """the committed STL zips (mold, hold-down, cord and clay) with the job that is kept beside them, through the manifest; (numbers, failing rows, failing gates)"""
    import zipfile
    from phlasma.cad import verify as V
    stl = os.path.join(tmp, "stl")
    os.makedirs(stl)
    for z in ("assembled", "seals"):
        with zipfile.ZipFile(os.path.join(d, "stl", f"k-mold-reve-{z}-stl.zip")) as f:
            for n in f.namelist():
                if n.endswith(".stl"):
                    open(os.path.join(stl, os.path.basename(n)), "wb").write(f.read(n))
    dd = os.path.join(ROOT, "examples", "cad", "k_mold")
    man = json.load(open(os.path.join(dd, "k_mold.verify.json")))
    man["_dir"] = dd
    run = man["stages"]["run"][0]
    run["job"] = os.path.join(d, run["job"])
    run["set"] = {"mold": stl}
    r = V.verify(man, os.path.join(tmp, "st"), NOP)
    rep = [os.path.join(p, f) for p, _, fs in os.walk(os.path.join(tmp, "st", "work")) for f in fs if f == "mold_report.json"]
    m = json.load(open(rep[0]))
    st = json.load(open(os.path.join(d, "reports", "mold_fea_stack.json")))
    top = {}
    for rows in st["cases"].values():
        for n, v in rows.items():
            if n[0] != "_":
                top[n] = max(top.get(n, 0.0), v["stress_MPa"])
    from phlasma.cad import moldcheck as MC
    got = {"cast_l_below_rim": m["cast_l_below_rim"], "seal_bodies": m["seals"]["count"], "core_uplift_n": m["holddown"]["core_uplift_n"], "shrink_margin": m["shrink"]["margin"], "shrink_margin_solved": m["shrink"]["fe"]["margin"],
           "load_path": m["load_path"]["pieces"], "air_gaps": len(m["air_gaps"]), "stack_MPa": {n: top[n] for n in ("BASE", "KA3", "KA5", "KC1", "KB2", "HD4", "HD7")}}
    return got, bool(r["checks"]["no_requirement_failed"]["pass"]), sorted({f["kind"] for f in m["flags"]} & set(MC.BLOCKING))


def test_k_mold_still_gives_the_recorded_numbers(tmp_path):
    d = kmold_dir()
    if not d:
        pytest.skip("NOT RUN: the K mold rev e STL set is not available here (set PHLASMA_KMOLD); this is not a pass")
    got, ok, failing = run_kmold(d, str(tmp_path))
    want = json.load(open(KBASE))
    assert failing == sorted(want["open_gates"]), f"failing gates {failing}, recorded as open {sorted(want['open_gates'])}"
    assert _close(got, want["numbers"]), f"k_mold moved:\n got  {json.dumps(got)}\n want {json.dumps(want['numbers'])}"
    assert ok == (not failing), "the sealed record and the gates disagree"
    if failing:
        pytest.xfail("the K mold does not pass, known and open: " + "; ".join(want["open_gates"].values()))


if __name__ == "__main__" and "--update" in sys.argv:
    import tempfile
    out = {}
    for k, f in CASES.items():
        with tempfile.TemporaryDirectory() as t:
            out[k] = f(t)
            print(k, json.dumps(out[k]))
    os.makedirs(os.path.dirname(BASE), exist_ok=True)
    json.dump(out, open(BASE, "w"), indent=1)
