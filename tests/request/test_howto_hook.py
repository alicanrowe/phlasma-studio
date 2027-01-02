"""`phlasma --set howto=true cad make` asks phlasma/cad/howto.py how to make a verified part. Nothing it does may change the part's record"""
import json
import sys
import types

import pytest

pytest.importorskip("build123d")
TEXT = "A round steel plate 80 mm across and 5 mm thick with four M6 clearance holes on a 60 mm bolt circle"


def run(tmp_path, monkeypatch, fn, **opts):
    import phlasma.cad
    from phlasma.request.run import make
    import phlasma.cad.howto as real
    mod = types.ModuleType("phlasma.cad.howto")
    mod.__dict__.update({k: v for k, v in vars(real).items() if not k.startswith("__")})          # the way a part is made is chosen with its limits (request/ways.py); only the asking is stood in for
    mod.for_make = fn
    monkeypatch.setitem(sys.modules, "phlasma.cad.howto", mod)
    monkeypatch.setattr(phlasma.cad, "howto", mod, raising=False)
    make({"text": TEXT}, str(tmp_path), lambda *a, **k: None, **opts)
    return json.load(open(tmp_path / "make.json"))


def test_the_hook_sees_the_part_and_cannot_change_it(tmp_path, monkeypatch):
    def fn(out, doc, log):
        seen.update(json.loads(json.dumps(doc)))
        doc["status"], doc["rows"] = "failed", []
        return {"result": "laser"}
    seen = {}
    d = run(tmp_path, monkeypatch, fn, howto="true")
    assert d["status"] == "verified" and d["rows"] and d["howto"] == {"result": "laser"}
    assert seen["flat"] is True and seen["files"]["dxf"] and seen["material"] and seen["process"] and seen["threads"] == [] and seen["stock"]["form"] == "plate"


def test_a_failure_in_it_leaves_the_part_verified(tmp_path, monkeypatch):
    def fn(out, doc, log):
        raise RuntimeError("no cutter")
    d = run(tmp_path, monkeypatch, fn, howto=True)
    assert d["status"] == "verified" and d["howto"]["result"] == "error" and "no cutter" in d["howto"]["why"]


def test_it_is_off_unless_asked(tmp_path, monkeypatch):
    def fn(out, doc, log):
        raise AssertionError("called")
    assert "howto" not in run(tmp_path, monkeypatch, fn)
