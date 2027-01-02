"""What stands in a list where there is no photograph: a sketch of the request itself, for every kind of part, in proportion to its own sizes."""
import json
import re

from phlasma.app.catalog import CATALOG
from tests.test_app_outline import node, pytestmark  # noqa: F401


def _draw(tmp_path, jobs):
    return node(tmp_path, "const say = (t, p, ...k) => ({ t, ...p, k: k.flat(9) }); document.createElementNS = (n, t) => { const e = { t, k: [], a: {}, setAttribute: (q, v) => { e.a[q] = v; }, append: (...x) => e.k.push(...x) }; return e; };\n"
                "const { sketch } = await import('./js/sketch.js');\nconsole.log(JSON.stringify(" + json.dumps(jobs) + ".map(([v, i]) => { const o = sketch(v, i); return o && o.k.map((p) => p.a); })));\n")


def _box(paths):
    q = [[float(x) for x in p.split()] for a in paths for p in re.split("[ML]", a["d"]) if p]
    return min(x for x, _ in q), min(y for _, y in q), max(x for x, _ in q), max(y for _, y in q)


def test_every_kind_of_part_has_a_sketch_that_fits_its_picture(tmp_path):
    jobs = [[v, [{"key": i["key"], "value": i.get("default")} for i in c["inputs"]]] for v, c in CATALOG.items() if v != "make"]
    for (verb, _), paths in zip(jobs, _draw(tmp_path, jobs)):
        assert paths and any(a.get("class") != "loose" for a in paths), verb
        x0, y0, x1, y1 = _box(paths)
        assert 0 < x0 < x1 < 320 and 0 < y0 < y1 < 240, verb


def test_a_sketch_follows_its_own_sizes_and_says_nothing_when_it_knows_nothing(tmp_path):
    wide, tall, none = _draw(tmp_path, [["clamp", [{"key": "opening_mm", "value": 40}, {"key": "throat_mm", "value": 120}]], ["clamp", [{"key": "opening_mm", "value": 160}, {"key": "throat_mm", "value": 40}]], ["make", []]])
    shape = [(b[2] - b[0]) / (b[3] - b[1]) for b in map(_box, (wide, tall))]
    assert shape[0] > 1 > shape[1] and none is None
