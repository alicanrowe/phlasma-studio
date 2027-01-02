"""The outline drawn while a part is worked out: only what was asked for is solid, and a request with too little in it gives none."""
import json
import os
import shutil
import subprocess

import pytest

import phlasma

JS = os.path.join(os.path.dirname(phlasma.__file__), "app", "static", "js")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def plan(tmp_path, *inputs):
    js = tmp_path / "js"
    shutil.copytree(JS, js, ignore=shutil.ignore_patterns("view3d"))
    (tmp_path / "package.json").write_text('{"type": "module"}')
    rows = [{"key": k, "value": v, "unit": u, "source": s, "label": name[0] if name else k} for k, v, u, s, *name in inputs]
    (tmp_path / "t.js").write_text("globalThis.addEventListener = () => {}; globalThis.matchMedia = () => ({});\n"
                                   "const { plan } = await import('./js/outline.js');\nconsole.log(JSON.stringify(plan(" + json.dumps(rows) + ")));\n")
    r = subprocess.run(["node", "t.js"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_plate_with_every_size_given_is_all_solid(tmp_path):
    p = plan(tmp_path, ("size_x", 120, "mm", "stated"), ("size_y", 80, "mm", "stated"), ("size_z", 8, "mm", "stated"), ("i0_screw", "M6", "", "stated"), ("i0_count", 4, "", "stated"), ("i0_dx", 100, "mm", "stated"), ("i0_dy", 60, "mm", "stated"))
    assert not p["dashed"] and len([x for x in p["lines"] if len(x["pts"]) > 40]) == 4
    assert [m["text"].replace("\u2060", "").replace("\u2009", " ") for m in p["marks"]] == ["120 mm", "80 mm", "8 mm", "4 \u00d7 M6"]


def test_a_bracket_is_dashed_and_its_load_is_where_it_was_asked_for(tmp_path):
    p = plan(tmp_path, ("i0_screw", "M8", "", "stated"), ("i0_count", 2, "", "stated"), ("i0_dx", 64, "mm", "assumed"), ("load0", 300, "N", "stated"), ("load0_dir", "down", "", "assumed"), ("i1_reach", 100, "mm", "stated"))
    arrow = next(m for m in p["marks"] if m.get("arrow"))
    assert p["dashed"] and arrow["sure"] and [q[0] for q in arrow["arrow"]] == [100, 100] and arrow["arrow"][0][2] > arrow["arrow"][1][2]
    assert not next(m for m in p["marks"] if "apart" in m["text"])["sure"]          # a spacing nobody gave is grey


def test_too_little_to_draw_gives_no_outline(tmp_path):
    assert plan(tmp_path, ("material", "A36", "", "assumed")) is None


def test_a_wooden_bracket_with_wood_screws_is_drawn(tmp_path):
    """a walnut bracket stopped the page: its screws have a name of their own, and no thread to measure them by"""
    p = plan(tmp_path, ("size_x", 254, "mm", "stated", "Depth"), ("size_y", 44, "mm", "assumed", "Board thickness"), ("i0_wscrew", "#14", "", "assumed"), ("i0_count", 2, "", "stated"), ("i0_dy", 140, "mm", "assumed"), ("load0", 30, "kg", "stated"), ("load0_dir", "down", "", "assumed"), ("i1_reach", 254, "mm", "assumed"))
    assert any("#14" in m["text"] for m in p["marks"]) and any(m.get("arrow") for m in p["marks"])
