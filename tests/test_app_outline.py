"""The outline drawn while a part is worked out: only what was asked for is solid, and a request with too little in it gives none."""
import json
import os
import re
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


def node(tmp_path, code):
    """run a few lines against the window's own modules, with just enough of a page for them to load"""
    top = os.path.dirname(JS)
    js = tmp_path / "js"
    shutil.copytree(JS, js)
    three = "file://" + os.path.join(top, "vendor", "three.module.js")
    for f in js.rglob("*.js"):
        f.write_text(f.read_text().replace("'/vendor/three.module.js'", f"'{three}'"))
    (tmp_path / "package.json").write_text('{"type": "module"}')
    (tmp_path / "t.js").write_text("""globalThis.addEventListener = () => {}; globalThis.matchMedia = () => ({});
class El { constructor(tag) { this.tag = tag; this.at = {}; this.kids = []; } setAttribute(k, v) { this.at[k] = v; } append(...x) { this.kids.push(...x); } }
globalThis.CSSStyleSheet = class { replaceSync() {} };
globalThis.document = { adoptedStyleSheets: [], createElementNS: (_, t) => new El(t), createElement: (t) => new El(t) };
""" + code)
    r = subprocess.run(["node", "t.js"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_no_line_of_the_outline_runs_through_its_words(tmp_path):
    rows = [{"key": k, "value": v, "unit": u, "source": "stated", "label": k} for k, v, u in (
        ("i0_screw", "M8", ""), ("i0_count", 2, ""), ("i0_dy", 64, "mm"), ("load0", 300, "N"), ("load0_dir", "down", ""), ("i1_reach", 90, "mm"))]
    kids = node(tmp_path, "const { outline } = await import('./js/outline.js');\nconsole.log(JSON.stringify(outline(" + json.dumps(rows) + ", 900, 520).el.kids));\n")
    texts = [k for k in kids if k["tag"] == "text"]
    assert [k["tag"] for k in kids[-len(texts):]] == ["text"] * len(texts) and len(texts) == 4          # the words lie over the lines, never under them
    runs = [[[float(x) for x in re.split(r"[ ,]", p)] for p in sub.split("L")] for k in kids if k["tag"] == "path" for sub in k["at"]["d"].split("M") if sub]
    for t in texts:
        wide = 7 * len(t["kids"][0])
        x = t["at"]["x"] - {"start": 0, "middle": wide / 2, "end": wide}[t["at"]["text-anchor"]]
        for run in runs:
            for (ax, ay), (bx, by) in zip(run, run[1:]):
                for n in range(101):
                    px, py = ax + (bx - ax) * n / 100, ay + (by - ay) * n / 100
                    assert not (x < px < x + wide and t["at"]["y"] - 11 < py < t["at"]["y"] + 3), t["kids"]


def test_a_change_finds_the_label_it_is_about(tmp_path):
    got = node(tmp_path, """const { isFor } = await import('./js/view3d/dims.js'); const t = { label: 'Thickness', pin: 'hold_t' }, w = { label: 'Width', input: 'size_y' };
console.log(JSON.stringify([isFor(t, 'thick'), isFor(t, 'hold_t'), isFor(w, 'size_y'), isFor(w, 'thick')]));
""")
    assert got == [True, True, True, False]


def test_two_boards_of_one_wood_do_not_share_a_figure(tmp_path):
    seeds = node(tmp_path, """const { boards } = await import('./js/view3d/wood.js'); const fin = (name, ext) => ({ name, ext, mid: [0, 0, 0], axis: [0, 0, 1], grain: [1, 0, 0], given: [1, 0, 0], size: Math.max(...ext) });
console.log(JSON.stringify([fin('a', [200, 60, 20]), fin('b', [200, 60, 20]), fin('a', [300, 60, 20]), fin('a', [200, 60, 20])].map((f) => boards('white_oak', f).u.uSeed.value)));
""")
    assert seeds[0] != seeds[1] and seeds[0] != seeds[2] and seeds[0] == seeds[3]          # the same part is always the same board
