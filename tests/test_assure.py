"""assure: seal / verify / markings / licences / demo path / the plate mesher that replaced Triangle."""
import copy, json, os
import numpy as np
import pytest
from shapely.geometry import Point, Polygon

from phlasma.assure import licenses as L, markings as M, seal as S, verify as V
from phlasma.cad.mesh2d import mesh_polygon
from phlasma.core.cli import main as cli

REC = {"design": {"name": "t", "revision": "A"}, "data_class": "x",
       "requirements": [{"id": "R1", "text": "a", "status": "verified_simulated", "safety": {"p_pass": 1.0}},
                        {"id": "R2", "text": "b", "status": "unverified", "result": {"why": "none"}}],
       "counts": {"verified_simulated": 1, "verified_imported": 0, "failed": 0, "unverified": 1}, "status": "not_fully_verified",
       "solver_benchmarks": {"pass_": True, "cases": []},
       "traceability": {"input_sha256": {}, "inputs_missing": []}, "data_handling": {"declared_class": "public-unclassified", "marking_scan": {"findings": []}}}


def ok(f):
    return all(x["ok"] for x in f)


def test_seal_roundtrip_and_tamper():
    s = S.seal(REC, signer="t")
    assert ok(V.verify(s))
    t = copy.deepcopy(s); t["requirements"][1]["status"] = "verified_simulated"
    assert not ok(V.verify(t))                                      # edited after sealing
    t = copy.deepcopy(s); t["seal"]["sealed_at"] = "2020-01-01T00:00:00+0000"
    assert not ok(V.verify(t))                                      # seal metadata is covered too


def test_unsealed_is_rejected():
    assert not ok(V.verify(REC))


def test_status_must_follow_rows():
    r = copy.deepcopy(REC); r["status"] = "verified"
    assert not ok(V.verify(S.seal(r)))                              # sealed, but claims more than its rows say


def test_chain_link():
    a = S.seal(REC)
    b = S.seal(REC, prev_digest=a["seal"]["digest"])
    assert ok(V.verify(b, prev=a))
    assert not ok(V.verify(S.seal(REC, prev_digest="0" * 64), prev=a))


def test_input_change_detected(tmp_path):
    p = tmp_path / "in.txt"; p.write_text("one")
    import hashlib
    r = copy.deepcopy(REC); r["traceability"]["input_sha256"] = {"in.txt": hashlib.sha256(b"one").hexdigest()}
    s = S.seal(r)
    assert ok(V.verify(s, str(tmp_path)))
    p.write_text("two")
    assert not ok(V.verify(s, str(tmp_path)))


def test_signature(tmp_path):
    pytest.importorskip("cryptography")
    pub = S.new_keypair(str(tmp_path / "k.pem"))
    s = S.seal(REC, key_path=str(tmp_path / "k.pem"))
    assert ok(V.verify(s, expected_public_key=pub))
    assert not ok(V.verify(s, expected_public_key="00" * 32))
    s["seal"]["signature"] = "00" * 64
    assert not ok(V.verify(s))


@pytest.mark.parametrize("text,kind", [("DISTRIBUTION STATEMENT C", "export control"), ("this is ITAR data", "export control"), ("CUI//SP-CTI", "CUI"),
                                       ("SECRET//NOFORN", "classified"), ("FOR OFFICIAL USE ONLY", "proprietary")])
def test_markings_found(text, kind):
    assert any(h["kind"] == kind for h in M.scan_text(text))


def test_markings_not_triggered_by_plain_text():
    assert not M.scan_text("a 6061 bracket, 200 N load, circuit of 24 V; secret sauce is not a marking")


def test_marking_blocks_record(tmp_path):
    r = copy.deepcopy(REC); r["data_handling"]["marking_scan"]["findings"] = [{"file": "x", "kind": "CUI", "match": "CUI//"}]
    assert not ok(V.verify(S.seal(r)))


def test_licence_audit_blocks_triangle_and_gpl():
    assert L.classify("GNU General Public License v3 (GPLv3)") == "block"
    assert L.classify("MIT License") == "ok" and L.classify("LGPL-3.0") == "review" and L.classify("UNKNOWN") == "review"
    rows = {r["name"].lower(): r["verdict"] for r in L.audit(["triangle"])}
    if "triangle" in rows:
        assert rows["triangle"] == "block"


def test_core_dependencies_have_no_blocked_licence():
    import tomllib
    pp = tomllib.load(open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml"), "rb"))["project"]
    core = [d.split(">")[0].split("=")[0].split("[")[0] for d in pp["dependencies"]]
    assert not [r for r in L.audit(core) if r["verdict"] == "block"]
    assert "triangle" not in core and "bpy" not in core


def test_nothing_imports_triangle():
    import re, glob
    root = os.path.join(os.path.dirname(__file__), "..", "phlasma")
    bad = [f for f in glob.glob(root + "/**/*.py", recursive=True) if re.search(r"^\s*(import triangle|from triangle)", open(f, encoding="utf-8").read(), re.M)]
    assert not bad


def test_mesher_covers_polygon_with_holes():
    poly = Polygon([(0, 0), (100, 0), (100, 80), (0, 80)]).difference(Point(30, 40).buffer(10)).difference(Point(70, 20).buffer(5))
    P, T = mesh_polygon(poly, 2.0)
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    area = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    assert abs(area.sum() - poly.area) < 0.005 * poly.area and len(P) > 1000


def test_demo_path(tmp_path):
    from phlasma.assure.verbs import demo
    from phlasma.core.jobs import run_verb
    r = run_verb("assure", "demo", demo, None, str(tmp_path), echo=False)
    assert r["status"] == "ok", r
    assert r["metrics"]["steps"]["tampered_copy_rejected"] and r["metrics"]["design_status"] == "not_fully_verified"
    assert os.path.exists(tmp_path / "4_report" / "report.html")


def test_cli_version(capsys):
    assert cli(["--version"]) == 0 and "phlasma 0.2" in capsys.readouterr().out


def _req(port, method, path, tok=None, body=None):
    import urllib.request, urllib.error
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=None if body is None else json.dumps(body).encode(),
                               headers={"Authorization": f"Bearer {tok}"} if tok else {})
    try:
        with urllib.request.urlopen(r) as x:
            return x.status, x.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_registry_service(tmp_path):
    import threading
    from phlasma.assure.service import make_server
    srv, store = make_server(str(tmp_path), port=0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        eng, view, adm = store.add_user("e", "engineer"), store.add_user("v", "viewer"), store.add_user("a", "admin")
        assert "token_sha256" in open(tmp_path / "users.json").read() and eng not in open(tmp_path / "users.json").read()
        a = S.seal(REC); b = S.seal(REC, prev_digest=a["seal"]["digest"])
        assert _req(port, "GET", "/healthz")[0] == 200
        assert _req(port, "GET", "/v1/records")[0] == 401 and _req(port, "GET", "/v1/records", "wrong")[0] == 401
        assert _req(port, "POST", "/v1/records", view, a)[0] == 403
        assert _req(port, "POST", "/v1/records", eng, a)[0] == 201 and _req(port, "POST", "/v1/records", eng, a)[0] == 200
        assert _req(port, "POST", "/v1/records", eng, b)[0] == 201
        bad = copy.deepcopy(a); bad["requirements"][1]["status"] = "verified_simulated"
        assert _req(port, "POST", "/v1/records", eng, bad)[0] == 422
        assert _req(port, "POST", "/v1/records", eng, REC)[0] == 400          # unsealed
        code, txt = _req(port, "GET", "/v1/records", view)
        assert code == 200 and len(json.loads(txt)) == 2
        code, txt = _req(port, "GET", f"/v1/records/{b['seal']['digest']}/verify", view)
        assert code == 200 and json.loads(txt)["accepted"]
        assert "Evidence record" in _req(port, "GET", f"/v1/records/{a['seal']['digest']}/report", view)[1]
        chain = json.loads(_req(port, "GET", "/v1/designs/t", view)[1])
        assert [c["digest"] for c in chain] == [a["seal"]["digest"], b["seal"]["digest"]]
        assert _req(port, "GET", "/v1/audit", eng)[0] == 403
        assert any(r["code"] == 401 for r in json.loads(_req(port, "GET", "/v1/audit", adm)[1]))
        assert _req(port, "GET", "/v1/records/../../etc/passwd", view)[0] == 404
    finally:
        srv.shutdown()


def test_import_requirements_and_diff(tmp_path):
    from phlasma.assure import tools as T
    c = tmp_path / "r.csv"
    c.write_text("id,text,source,kind,value,limit,op,unit,from\nR1,Mass under 1 kg,spec 3.1,imported,0.8,1,<=,kg,CAD mass report\nR2,Survives drop,spec 4.2,,,,,,\n")
    reqs = T.requirements_from_csv(str(c))
    assert [r["verify"]["kind"] for r in reqs] == ["imported", "none"]
    (tmp_path / "bad.csv").write_text("id,text,kind\nR1,x,imported\n")
    with pytest.raises(ValueError):
        T.requirements_from_csv(str(tmp_path / "bad.csv"))
    r2 = copy.deepcopy(REC); r2["requirements"][1].update(status="verified_simulated", safety={"p_pass": 0.9}); r2["counts"] = {"verified_simulated": 2, "verified_imported": 0, "failed": 0, "unverified": 0}; r2["status"] = "verified"
    r2["calibration"] = {"still_assumed": []}; r1 = copy.deepcopy(REC); r1["calibration"] = {"still_assumed": ["struct.model_error"]}
    a = S.seal(r1); b = S.seal(r2, prev_digest=a["seal"]["digest"])
    d = T.diff(a, b)
    assert d["chained"] and d["status"] == ["not_fully_verified", "verified"] and d["requirements"][0]["id"] == "R2" and d["newly_measured"] == ["struct.model_error"]
    assert not T.diff(a, S.seal(r2))["chained"]


def test_bundle_manifest_signature(tmp_path):
    pytest.importorskip("cryptography")
    from phlasma.assure import tools as T
    (tmp_path / "wheelhouse").mkdir(); w = tmp_path / "wheelhouse" / "a.whl"; w.write_bytes(b"abc")
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"files": {"a.whl": T.sha(str(w))}}))
    pub = S.new_keypair(str(tmp_path / "k.pem")); T.sign_manifest(str(tmp_path), str(tmp_path / "k.pem"))
    assert all(o for o, _ in T.verify_bundle(str(tmp_path), pub))
    w.write_bytes(b"abd")
    assert not all(o for o, _ in T.verify_bundle(str(tmp_path), pub))
    w.write_bytes(b"abc"); (tmp_path / "wheelhouse" / "evil.whl").write_bytes(b"x")
    assert not all(o for o, _ in T.verify_bundle(str(tmp_path), pub))
    (tmp_path / "wheelhouse" / "evil.whl").unlink()
    assert not all(o for o, _ in T.verify_bundle(str(tmp_path), "00" * 32))


def test_registry_token_expiry_rotation_revoke_and_lockout(tmp_path):
    import threading
    from phlasma.assure import service as SV
    srv, store = SV.make_server(str(tmp_path), port=0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        t1 = store.add_user("a", "viewer")
        assert _req(port, "GET", "/v1/records", t1)[0] == 200
        t2 = store.add_user("a", "viewer")                              # rotation: old token dead at once
        assert _req(port, "GET", "/v1/records", t1)[0] == 401 and _req(port, "GET", "/v1/records", t2)[0] == 200
        short = store.add_user("b", "viewer", days=0.0000001)           # expires within a moment
        import time; time.sleep(0.05)
        assert _req(port, "GET", "/v1/records", short)[0] == 401
        store.revoke_user("a")
        assert _req(port, "GET", "/v1/records", t2)[0] == 401
        t3 = store.add_user("c", "viewer")
        codes = [_req(port, "GET", "/v1/records", "bad")[0] for _ in range(SV.FAIL_LIMIT + 2)]
        assert codes[-1] == 429
        assert _req(port, "GET", "/v1/records", t3)[0] == 429           # the address is locked out, even with a good token
    finally:
        srv.shutdown()


def test_registry_sso_hooks_and_garbage_input(tmp_path):
    import http.client, os, random, threading
    from phlasma.assure import service as SV

    def hook(h):
        if h.get("X-Corp-User") == "ldap-ana":
            return ("ana", "engineer")
        if h.get("X-Corp-User") == "boom":
            raise RuntimeError("ldap down")
        return None
    srv, store = SV.make_server(str(tmp_path), port=0, auth_hook=hook, proxy_secret="s3cret")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def raw(method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse(); out = (r.status, r.read()); c.close()
        return out
    try:
        assert raw("GET", "/v1/records", {"X-Corp-User": "ldap-ana"})[0] == 200
        assert raw("GET", "/v1/records", {"X-Corp-User": "boom"})[0] == 401          # a broken hook denies
        assert raw("GET", "/v1/records", {"X-Remote-User": "x", "X-Remote-Role": "admin"})[0] == 401   # no secret, no trust
        assert raw("GET", "/v1/records", {"X-Phlasma-Proxy-Secret": "wrong", "X-Remote-User": "x", "X-Remote-Role": "admin"})[0] == 401
        assert raw("GET", "/v1/audit", {"X-Phlasma-Proxy-Secret": "s3cret", "X-Remote-User": "ops", "X-Remote-Role": "admin"})[0] == 200
        assert raw("GET", "/v1/audit", {"X-Phlasma-Proxy-Secret": "s3cret", "X-Remote-User": "ops", "X-Remote-Role": "root"})[0] == 401
        # garbage must never produce a 500 or a stored record
        tok = store.add_user("e", "engineer", days=0)
        rnd = random.Random(1)
        bodies = [b"", b"{", b"[]", b"null", b'{"seal": 5}', b'{"seal": {"digest": "x"}}', os.urandom(2000), b'{"seal":{"digest":"' + b"a" * 64 + b'"},"requirements":"x"}',
                  json.dumps({"seal": {"digest": "0" * 64}, "requirements": [{}], "counts": [], "status": 1, "design": 3}).encode()]
        bodies += [bytes(rnd.getrandbits(8) for _ in range(rnd.randint(1, 300))) for _ in range(30)]
        for b in bodies:
            code, _ = raw("POST", "/v1/records", {"Authorization": f"Bearer {tok}", "Content-Length": str(len(b))}, b)
            assert code in (400, 413, 422), (code, b[:40])
        for path in ["/v1/records/" + "z" * 64, "/v1/records/%2e%2e%2fusers.json", "/v1/designs/" + "a" * 500, "/v1/designs/../x", "/%00", "/v1/records/" + "a" * 64 + "/verify"]:
            assert raw("GET", path, {"Authorization": f"Bearer {tok}"})[0] in (400, 404)
        assert os.listdir(tmp_path / "records") == []
    finally:
        srv.shutdown()


REQIF = """<?xml version="1.0" encoding="UTF-8"?>
<REQ-IF xmlns="http://www.omg.org/spec/ReqIF/20110401/reqif.xsd" xmlns:xhtml="http://www.w3.org/1999/xhtml"><THE-HEADER/>
<CORE-CONTENT><REQ-IF-CONTENT>
<SPEC-TYPES><SPEC-OBJECT-TYPE IDENTIFIER="T1" LONG-NAME="Req"><SPEC-ATTRIBUTES>
 <ATTRIBUTE-DEFINITION-XHTML IDENTIFIER="AD-T" LONG-NAME="ReqIF.Text"/><ATTRIBUTE-DEFINITION-STRING IDENTIFIER="AD-ID" LONG-NAME="ReqIF.ForeignID"/>
</SPEC-ATTRIBUTES></SPEC-OBJECT-TYPE></SPEC-TYPES>
<SPEC-OBJECTS>
 <SPEC-OBJECT IDENTIFIER="o2"><VALUES>
   <ATTRIBUTE-VALUE-STRING THE-VALUE="SYS-2"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>AD-ID</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING>
   <ATTRIBUTE-VALUE-XHTML><DEFINITION><ATTRIBUTE-DEFINITION-XHTML-REF>AD-T</ATTRIBUTE-DEFINITION-XHTML-REF></DEFINITION><THE-VALUE><xhtml:div>Operates at <xhtml:b>-20 C</xhtml:b> ambient</xhtml:div></THE-VALUE></ATTRIBUTE-VALUE-XHTML>
 </VALUES></SPEC-OBJECT>
 <SPEC-OBJECT IDENTIFIER="o1"><VALUES>
   <ATTRIBUTE-VALUE-XHTML><DEFINITION><ATTRIBUTE-DEFINITION-XHTML-REF>AD-T</ATTRIBUTE-DEFINITION-XHTML-REF></DEFINITION><THE-VALUE><xhtml:div>Mass under 5 kg</xhtml:div></THE-VALUE></ATTRIBUTE-VALUE-XHTML>
 </VALUES></SPEC-OBJECT>
</SPEC-OBJECTS>
<SPECIFICATIONS><SPECIFICATION IDENTIFIER="s1"><CHILDREN>
 <SPEC-HIERARCHY IDENTIFIER="h1"><OBJECT><SPEC-OBJECT-REF>o1</SPEC-OBJECT-REF></OBJECT></SPEC-HIERARCHY>
 <SPEC-HIERARCHY IDENTIFIER="h2"><OBJECT><SPEC-OBJECT-REF>o2</SPEC-OBJECT-REF></OBJECT></SPEC-HIERARCHY>
</CHILDREN></SPECIFICATION></SPECIFICATIONS>
</REQ-IF-CONTENT></CORE-CONTENT></REQ-IF>"""


def test_reqif_import(tmp_path):
    from phlasma.assure import tools as T
    p = tmp_path / "r.reqif"; p.write_text(REQIF)
    r = T.requirements_from_reqif(str(p))
    assert [x["id"] for x in r] == ["o1", "SYS-2"]                           # hierarchy order; ForeignID preferred
    assert r[1]["text"] == "Operates at -20 C ambient" and all(x["verify"]["kind"] == "none" for x in r)
    for bad in ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><REQ-IF/>', "<REQ-IF/>"):
        (tmp_path / "b.reqif").write_text(bad)
        with pytest.raises(ValueError):
            T.requirements_from_reqif(str(tmp_path / "b.reqif"))


PROR = """<?xml version="1.0" encoding="UTF-8"?>
<REQ-IF xmlns="http://www.omg.org/spec/ReqIF/20110401/reqif.xsd"><CORE-CONTENT><REQ-IF-CONTENT><SPEC-TYPES><SPEC-OBJECT-TYPE IDENTIFIER="T"><SPEC-ATTRIBUTES>
<ATTRIBUTE-DEFINITION-STRING IDENTIFIER="a-id" LONG-NAME="ID"/><ATTRIBUTE-DEFINITION-STRING IDENTIFIER="a-ti" LONG-NAME="Title"/><ATTRIBUTE-DEFINITION-STRING IDENTIFIER="a-de" LONG-NAME="Description"/>
</SPEC-ATTRIBUTES></SPEC-OBJECT-TYPE></SPEC-TYPES><SPEC-OBJECTS>
<SPEC-OBJECT IDENTIFIER="h"><VALUES><ATTRIBUTE-VALUE-STRING THE-VALUE="Performance"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>a-ti</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING></VALUES></SPEC-OBJECT>
<SPEC-OBJECT IDENTIFIER="r1"><VALUES>
<ATTRIBUTE-VALUE-STRING THE-VALUE="SRS-7"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>a-id</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING>
<ATTRIBUTE-VALUE-STRING THE-VALUE="Range"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>a-ti</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING>
<ATTRIBUTE-VALUE-STRING THE-VALUE="The platform shall cover 20 km"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>a-de</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING></VALUES></SPEC-OBJECT>
<SPEC-OBJECT IDENTIFIER="r2"><VALUES>
<ATTRIBUTE-VALUE-STRING THE-VALUE="SRS-8"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>a-id</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING>
<ATTRIBUTE-VALUE-STRING THE-VALUE="Runs on battery"><DEFINITION><ATTRIBUTE-DEFINITION-STRING-REF>a-ti</ATTRIBUTE-DEFINITION-STRING-REF></DEFINITION></ATTRIBUTE-VALUE-STRING></VALUES></SPEC-OBJECT>
</SPEC-OBJECTS></REQ-IF-CONTENT></CORE-CONTENT></REQ-IF>"""


def test_reqif_prostyle_id_title_description(tmp_path):
    """shape of Eclipse ProR exports (tested by hand on the six RMF sample files): ID / Title / Description, headings without an ID"""
    from phlasma.assure import tools as T
    (tmp_path / "p.reqif").write_text(PROR)
    r = T.requirements_from_reqif(str(tmp_path / "p.reqif"))
    assert [(x["id"], x["text"]) for x in r] == [("SRS-7", "Range: The platform shall cover 20 km"), ("SRS-8", "Runs on battery")]
