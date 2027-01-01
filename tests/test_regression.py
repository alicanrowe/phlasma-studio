"""Regression: re-run the flagship designs end to end on every pull request and compare the numbers that matter with the recorded baselines (tests/regression/baselines.json).
Cases: Stinger r14 (phlasma verify, 22 rows), the C-clamp, the honing guide, the two-axis stage. The K mold needs the rev d STL set (built from a private repository), so on CI
it is reported as NOT RUN, never as passed; set PHLASMA_KMOLD to the folder of built STLs to run it.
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


def test_k_mold_is_reported_not_run_unless_the_stl_set_is_present():
    d = os.environ.get("PHLASMA_KMOLD")
    if not d or not os.path.isdir(d):
        pytest.skip("NOT RUN: the K mold rev d STL set is not available here (set PHLASMA_KMOLD); this is not a pass")
    from phlasma.cad import verify as V
    dd = os.path.join(ROOT, "examples", "cad", "k_mold")
    man = json.load(open(os.path.join(dd, "k_mold.verify.json")))
    man["_dir"] = dd
    man["stages"]["run"][0]["set"] = {"mold": d}
    r = V.verify(man, os.path.join(os.environ.get("TMPDIR", "/tmp"), "kmold_reg"), NOP)
    assert r["checks"]["no_requirement_failed"]["pass"]


if __name__ == "__main__" and "--update" in sys.argv:
    import tempfile
    out = {}
    for k, f in CASES.items():
        with tempfile.TemporaryDirectory() as t:
            out[k] = f(t)
            print(k, json.dumps(out[k]))
    os.makedirs(os.path.dirname(BASE), exist_ok=True)
    json.dump(out, open(BASE, "w"), indent=1)
