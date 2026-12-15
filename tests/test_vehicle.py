"""phlasma cad vehicle: one sentence in, one sealed and accepted evidence record out (a two-part stand-in model keeps it fast)."""
import json
import os
import tempfile

from phlasma.cad import verbs as V
from phlasma.core.jobs import run_verb

MODEL = '''
import re
from build123d import Box
from phlasma.cad.mech import Mech, T


def from_sentence(sentence, log=print):
    req = {"max_kg": float(re.search(r"under ([0-9.]+) kg", sentence).group(1))}
    m = Mech("stand-in")
    m.add("base", shape=Box(60, 60, 8), material="aluminium", process="machined")
    m.add("arm", shape=Box(40, 8, 6), material="aluminium", process="machined")
    m.revolute("hinge", "base", "arm", origin=T(0, 0, 12), limits=(-45.0, 45.0))
    return m, req, {"mass_kg": MASS}


def evidence_requirements(req, p, rep):
    return [{"id": "R1", "text": "mass under the limit", "source": "sentence",
             "verify": {"kind": "imported", "value": p["mass_kg"], "limit": req["max_kg"], "op": "<=", "unit": "kg", "from": "design/mech_report.json"}},
            {"id": "R2", "text": "bench test", "source": "rule", "verify": {"kind": "none", "why": "nothing built"}}]
'''


def run(mass):
    d = tempfile.mkdtemp()
    open(os.path.join(d, "m.py"), "w").write(MODEL.replace("MASS", str(mass)))
    out = os.path.join(d, "run")
    r = run_verb("cad", "vehicle", V.VERBS["vehicle"], {"model": "m.py", "sentence": "a hinge under 2 kg", "n": 6, "_dir": d}, out, echo=False)
    return r, out


def test_sentence_to_sealed_record():
    r, out = run(1.5)
    assert r["status"] == "ok", r
    rec = json.load(open(os.path.join(out, "seal", "sealed_record.json")))
    assert rec["seal"]["digest"] and rec["status"] == "not_fully_verified"          # the open bench test keeps it honest
    assert [q["status"] for q in rec["requirements"]] == ["verified_imported", "unverified", "verified_imported"]
    assert set(rec["traceability"]["input_sha256"]) >= {"design.json", "mech_report.json", "stand-in.step", "nx_check.json"}
    assert os.path.exists(os.path.join(out, "report", "report.html"))


def test_a_missed_requirement_fails_the_run():
    r, out = run(2.5)
    assert r["status"] == "check_failed" and "no_requirement_failed" in r["failed_checks"], r
