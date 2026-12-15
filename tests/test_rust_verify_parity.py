"""The Rust verifier (rust/phlasma-verify) must give the same verdicts and findings as phlasma.assure.verify, and write the same
canonical JSON the seal digest is computed over. Skipped when the binary is not built:
    cargo build --release --manifest-path rust/phlasma-verify/Cargo.toml
"""
import copy
import json
import os
import random
import subprocess
import sys

import pytest

from phlasma.assure import seal as S
from phlasma.assure import verify as V

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("PHLASMA_VERIFY_BIN") or os.path.join(ROOT, "rust", "phlasma-verify", "target", "release", "phlasma-verify")
pytestmark = pytest.mark.skipif(not os.path.exists(BIN), reason="rust verifier not built")

RECORDS = [os.path.join(ROOT, p) for p in (
    "examples/mech/stinger_r13.sealed_record.json",
    "experiments/open_hand/tendon_retension.sealed_record.json",
    "experiments/open_hand/tendon_creep.sealed_record.json",
    "experiments/speed_drone/swift_r1/swift.sealed_record.json")]


def _rust(path, base=None, prev=None, key=None):
    cmd = [BIN, "verify", path, "--json"] + (["--base", base] if base else ["--no-base"]) + (["--prev", prev] if prev else []) + (["--public-key", key] if key else [])
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode in (0, 1), p.stderr
    return p.returncode, json.loads(p.stdout)


def _norm(findings):
    return [(bool(f["ok"]), f["text"], json.loads(json.dumps(f.get("rows")))) for f in findings]


def _same(rec, tmp_path, base=None, prev=None, key=None, name="r.json"):
    p = tmp_path / name
    p.write_text(json.dumps(rec, indent=1))
    pv = None
    if prev is not None:
        pv = str(tmp_path / ("prev_" + name))
        open(pv, "w").write(json.dumps(prev))
    py = V.verify(json.load(open(p)), base, prev, key)
    code, rs = _rust(str(p), base, pv, key)
    assert _norm(py) == _norm(rs)
    assert code == (0 if V.accepted(py) else 1)
    return V.accepted(py)


@pytest.mark.parametrize("path", RECORDS)
def test_existing_records_same_findings(path, tmp_path):
    rec = json.load(open(path))
    base = os.path.dirname(path)
    py = V.verify(rec, base)
    code, rs = _rust(path, base)
    assert _norm(py) == _norm(rs)
    assert code == (0 if V.accepted(py) else 1)
    assert not V.accepted(py) or code == 0


@pytest.mark.parametrize("path", RECORDS)
def test_tampered_records_same_findings(path, tmp_path):
    rec = json.load(open(path))
    if not rec.get("requirements"):
        pytest.skip("not an evidence record (both verifiers reject it; covered by the first test)")
    rnd = random.Random(7)
    rejected = 0
    for i in range(12):
        t = copy.deepcopy(rec)
        kind = i % 6
        if kind == 0:
            t["requirements"][0]["status"] = "verified_simulated" if t["requirements"][0]["status"] != "verified_simulated" else "unverified"
        elif kind == 1:
            t["seal"]["digest"] = "0" * 64
        elif kind == 2:
            t["status"] = "verified"
        elif kind == 3:
            t["counts"]["failed"] = 99
        elif kind == 4:
            t["data_handling"] = {"declared_class": "undeclared"}
        else:
            t["requirements"][rnd.randrange(len(t["requirements"]))]["id"] = "É x"
        rejected += not _same(t, tmp_path, os.path.dirname(path), name=f"t{i}.json")
    assert rejected >= 10


def test_missing_and_odd_shapes(tmp_path):
    rec = json.load(open(RECORDS[0]))
    for mut in (lambda r: r.pop("seal"), lambda r: r.update(seal=None), lambda r: r.update(requirements=[]), lambda r: r.update(counts=None),
                lambda r: r["requirements"].append("x"), lambda r: r.update(traceability={"input_sha256": {"nope.dxf": "ab"}}),
                lambda r: r.update(data_handling={"declared_class": None}), lambda r: r["requirements"][0].update(result={"from": ""}, status="verified_imported"),
                lambda r: r["requirements"][0].update(status="verified_simulated", safety=[1]), lambda r: r["requirements"][0].pop("id")):
        t = copy.deepcopy(rec)
        mut(t)
        _same(t, tmp_path, os.path.dirname(RECORDS[0]))


def test_signed_chain_and_keys(tmp_path):
    pytest.importorskip("cryptography")
    key = str(tmp_path / "k.pem")
    pub = S.new_keypair(key)
    other = S.new_keypair(str(tmp_path / "k2.pem"))
    base_rec = {k: v for k, v in json.load(open(RECORDS[0])).items() if k != "seal"}
    r1 = S.seal(base_rec, signer="t", key_path=key)
    r2 = S.seal(base_rec, prev_digest=r1["seal"]["digest"], signer="t", key_path=key)
    base = os.path.dirname(RECORDS[0])
    assert _same(r1, tmp_path, base, key=pub, name="r1.json") or True
    for rec, prev, k in ((r1, None, pub), (r1, None, other), (r2, r1, pub), (r2, r2, pub), (r2, None, None)):
        _same(rec, tmp_path, base, prev=prev, key=k, name="s.json")
    bad = copy.deepcopy(r1)
    bad["seal"]["signature"] = bad["seal"]["signature"][:-2] + ("00" if not bad["seal"]["signature"].endswith("00") else "11")
    _same(bad, tmp_path, base, key=pub, name="bad.json")
    odd = copy.deepcopy(r1)
    odd["seal"]["public_key"] = "zz"
    _same(odd, tmp_path, base, name="odd.json")
    unsigned = S.seal(base_rec)
    _same(unsigned, tmp_path, base, key=pub, name="uns.json")


def _gen(rnd, depth=0):
    c = rnd.randrange(9 if depth < 4 else 6)
    if c == 0: return None
    if c == 1: return rnd.random() < .5
    if c == 2: return rnd.choice([0, -0, 1, -17, 2**63, -2**70, 10**30, rnd.randrange(-10**6, 10**6)])
    if c == 3:
        return rnd.choice([0.0, -0.0, 1.0, 0.1, 1e16, 1e15, 1e-5, 1e-4, 123456789012345678.0, 5e-324, 1.7976931348623157e308,
                           rnd.uniform(-1, 1), rnd.uniform(-1, 1) * 10 ** rnd.randrange(-30, 30), rnd.random() * 1e22, 2 ** 53 + 0.0])
    if c in (4, 5):
        alphabet = ["a", "Z", "é", "日", "😀", " ", "\x00", "\x1f", "\x7f", '"', "\\", "/", "\n", "\t", "\b", "\f", "\r", " ", "~"]
        return "".join(rnd.choice(alphabet) for _ in range(rnd.randrange(0, 8)))
    if c == 6: return [_gen(rnd, depth + 1) for _ in range(rnd.randrange(0, 5))]
    return {_gen(rnd, 9) if False else "".join(rnd.choice(["a", "b", "é", "😀", "ﬁ", "B", "_", "￿", "\U0001F600"]) for _ in range(rnd.randrange(0, 4))): _gen(rnd, depth + 1) for _ in range(rnd.randrange(0, 6))}


def test_canonical_json_matches_python_byte_for_byte(tmp_path):
    rnd = random.Random(2026)
    for i in range(300):
        doc = _gen(rnd)
        p = tmp_path / f"c{i}.json"
        p.write_text(json.dumps(doc, ensure_ascii=False))
        want = S.canonical(json.load(open(p)))
        got = subprocess.run([BIN, "canon", str(p)], capture_output=True).stdout
        assert got == want, (doc, want, got)
