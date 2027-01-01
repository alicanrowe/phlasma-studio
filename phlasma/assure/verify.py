"""Offline verification of a sealed evidence record. Returns a list of findings; the record is accepted only when every
finding is ok. Checks: seal digest (and signature), chain link, input files still hash the same, the record's own
counts and status agree with its requirement rows, nothing is called verified without a simulation or an imported
number behind it, solver benchmarks passed, data handling is declared and clean, and (rerun=True) the verdicts
reproduce when the embedded job is run again (the Monte Carlo is seeded, so they must).
"""
import json
import os

from . import seal as S

STATUSES = {"verified_simulated", "verified_imported", "failed", "unverified"}


def load(path):
    with open(path) as f:
        return json.load(f)


def _shape_ok(rec):
    """the record has the structure every check below reads; anything else is rejected, never crashed on"""
    try:
        return (isinstance(rec, dict) and isinstance(rec.get("requirements"), list) and all(isinstance(r, dict) for r in rec["requirements"])
                and isinstance(rec.get("counts", {}), dict) and isinstance(rec.get("design", {}), dict) and isinstance(rec.get("traceability", {}), dict)
                and isinstance(rec.get("data_handling", {}), dict) and isinstance(rec.get("solver_benchmarks", {}), dict)
                and isinstance(rec.get("seal", {}), dict) and all(isinstance(r.get("id", ""), str) and isinstance(r.get("status", ""), str) for r in rec["requirements"])
                and isinstance((rec.get("traceability") or {}).get("input_sha256", {}), dict))
    except Exception:  # noqa: BLE001
        return False


def verify(rec, base=".", prev=None, expected_public_key=None, rerun=False, require_sealed=True):
    if not _shape_ok(rec):
        return [dict(ok=False, text="record has the structure of an evidence record")]
    try:
        return _verify(rec, base, prev, expected_public_key, rerun, require_sealed)
    except Exception as e:  # noqa: BLE001 - a malformed record fails verification, it does not crash the verifier
        return [dict(ok=False, text=f"record could be checked ({type(e).__name__})")]


def _verify(rec, base, prev, expected_public_key, rerun, require_sealed):
    out = []

    def add(ok, text, **kw):
        out.append(dict(ok=bool(ok), text=text, **kw))

    if rec.get("seal") or require_sealed:
        for ok, t in S.check_seal(rec, expected_public_key):
            add(ok, t)
    if prev is not None:
        add(rec.get("seal", {}).get("prev_digest") == prev.get("seal", {}).get("digest"), "linked to the previous revision's digest")
    reqs = rec.get("requirements", [])
    add(reqs, "record has at least one requirement")
    bad = [r.get("id") for r in reqs if r.get("status") not in STATUSES]
    add(not bad, "every requirement ends in a known status", rows=bad)
    counts = {s: sum(r.get("status") == s for r in reqs) for s in STATUSES}
    add(counts == {k: rec.get("counts", {}).get(k) for k in STATUSES}, "stated counts equal the requirement rows")
    want = "failed" if counts["failed"] else ("verified" if not counts["unverified"] else "not_fully_verified")
    add(rec.get("status") == want, f"stated status '{rec.get('status')}' follows from the rows ('{want}')")
    weak = [r["id"] for r in reqs if r.get("status") == "verified_simulated" and (r.get("safety") or {}).get("p_pass") is None]
    add(not weak, "every simulated verdict carries a probability of passing", rows=weak)
    noimp = [r["id"] for r in reqs if r.get("status") == "verified_imported" and not (r.get("result") or {}).get("from")]
    add(not noimp, "every imported number names where it came from", rows=noimp)
    wrong = [r["id"] for r in reqs if r.get("status") in ("verified_imported", "failed") and not _number_agrees(r)]
    add(not wrong, "every imported number agrees with its own verdict", rows=wrong)
    add((rec.get("solver_benchmarks") or {}).get("pass_") is True, "solver benchmarks (textbook answers) passed when the record was made")
    tr = rec.get("traceability", {})
    changed, gone = [], []
    if base is None:
        add(True, "input hashes NOT re-checked here (the input files are not held by this machine); the customer re-checks them with the files")
    for p, h in ((tr.get("input_sha256") or {}).items() if base is not None else []):
        fp = os.path.join(base, p)
        if not os.path.exists(fp):
            gone.append(p)
        elif S.hashlib.sha256(open(fp, "rb").read()).hexdigest() != h:
            changed.append(p)
    if base is not None:
        add(not changed, "input files are unchanged since the record was made", rows=changed)
    if gone:
        add(False, "input files are present to re-hash", rows=gone)
    add(not tr.get("inputs_missing"), "no input listed in the job was missing when the record was made", rows=tr.get("inputs_missing"))
    dh = rec.get("data_handling") or {}
    add(dh.get("declared_class") not in (None, "undeclared"), f"data class declared (is '{dh.get('declared_class', 'undeclared')}')")
    add(not (dh.get("marking_scan") or {}).get("findings"), "no classification / export-control / CUI markings found in text inputs",
        rows=(dh.get("marking_scan") or {}).get("findings"))
    if rerun:
        out.extend(_rerun(rec, base))
    return out


def _number_agrees(r):
    """an imported row's status follows from the value, limit and operator printed beside it"""
    q = r.get("result") or {}
    if not {"value", "limit", "op"} <= set(q):
        return r.get("status") != "verified_imported" and r.get("check") != "imported"
    v, lim = q["value"], q["limit"]
    if q["op"] not in ("<=", ">=") or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < float("inf") for x in (v, lim)):
        return False
    return (v <= lim if q["op"] == "<=" else v >= lim) == (r["status"] == "verified_imported")


def _rerun(rec, base):
    from ..cad import evidence as Ev
    job = rec.get("job")
    if not job:
        return [dict(ok=False, text="record has no embedded job to re-run")]
    new = Ev.build(job, base)
    old = {r["id"]: r for r in rec["requirements"]}
    seen = {r["id"] for r in new["requirements"]}
    diffs = [r["id"] for r in rec["requirements"] if r["id"] not in seen]          # a row the job never held
    if len(old) != len(rec["requirements"]):
        diffs.append("duplicate ids")
    for r in new["requirements"]:
        o = old.get(r["id"])
        same = o and o["status"] == r["status"] and o.get("text") == r["text"] and all((o.get("result") or {}).get(k) == (r.get("result") or {}).get(k) for k in ("value", "limit", "op", "unit", "from"))
        if not same:
            diffs.append(r["id"])
            continue
        a, b = (o.get("safety") or {}).get("p_pass"), (r.get("safety") or {}).get("p_pass")
        if a is not None and b is not None and abs(a - b) > 1e-9:
            diffs.append(r["id"])
    return [dict(ok=not diffs, text="verdicts reproduce when the embedded job is run again", rows=diffs)]


def accepted(findings):
    return all(f["ok"] for f in findings)
