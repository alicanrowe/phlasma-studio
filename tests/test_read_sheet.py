"""read_sheet on sheets drawn here: what it finds, what it refuses, and what it admits it did not check. Misreadings are in tests/breakit/cases_read3.py."""
import json

import pytest

pytest.importorskip("skimage")
from phlasma.cad.read_sheet import read_sheet
from phlasma.core.jobs import BadJob
from tests.breakit.cases_read3 import Sheet

K = 5.0                                     # px per mm of every sheet here


def _sheet(tmp_path, grey=0, k=K, name="s.png"):
    """a 200 x 100 plate: a chain 60 + 90 + 50, and its length"""
    s = Sheet(grey=grey)
    x = [200 + k * v for v in (0, 60, 150, 200)]
    s.poly([(x[0], 400), (x[3], 400), (x[3], 400 + 100 * k), (x[0], 400 + 100 * k)])
    rows = [(x[0], x[1], 330, "60"), (x[1], x[2], 330, "90"), (x[2], x[3], 330, "50"), (x[0], x[3], 260, "200")]
    for v in x:
        s.line((v, 240), (v, 440 if v in (x[1], x[2]) else 400))
    for a, b, y, t in rows:
        s.line((a, y), (b, y))
        s.tip((a, y), (-1, 0))
        s.tip((b, y), (1, 0))
        s.text(((a + b) / 2, y - 18), t)
    p = tmp_path / name
    s.im.resize((1600, 1100)).save(p)
    return str(p), [{"id": t, "value": t, "kind": "length", "from": [a, y], "to": [b, y]} for a, b, y, t in rows]


def _run(tmp_path, **job):
    return read_sheet(job, str(tmp_path), lambda *a, **k: None)


def _ok(r, *names):
    return all(r["checks"][n]["pass"] for n in names)


@pytest.mark.parametrize("grey", [0, 205])
def test_black_and_pale_sheets_read_the_same(tmp_path, grey):
    p, dims = _sheet(tmp_path, grey)
    r = _run(tmp_path, image=p, dimensions=dims)
    assert _ok(r, *r["checks"]), r["checks"]
    scale = next(v["scale"]["px_per_unit"] for v in r["metrics"]["views"].values() if v.get("scale"))
    assert scale == pytest.approx(K, rel=2e-3)


def test_first_run_says_nothing_was_read(tmp_path):
    r = _run(tmp_path, image=_sheet(tmp_path)[0])
    assert any(n["check"] == "readings" for n in r["not_checked"])
    assert r["metrics"]["spans"] == 4 and r["outputs"]["cards"] and r["outputs"]["crops"]


def test_a_wrong_number_is_named_with_what_it_measures(tmp_path):
    p, dims = _sheet(tmp_path)
    dims[1]["value"] = "96"
    w = _run(tmp_path, image=p, dimensions=dims)["checks"]["readings_fit_the_drawing"]["wrong"]
    assert [x["id"] for x in w] == ["90"] and w[0]["drawn"] == pytest.approx(90, abs=0.3)


def test_measured_sizes_are_labelled_as_scaled(tmp_path):
    p, dims = _sheet(tmp_path)
    r = _run(tmp_path, image=p, dimensions=dims, measure=[{"id": "height", "from": [200, 400], "to": [200, 900]}])
    m = r["metrics"]["scaled_not_stated"]["height"]
    assert m["value"] == pytest.approx(100, abs=0.5) and "NOT stated" in m["source"]


def test_not_to_scale_is_listed_as_unchecked(tmp_path):
    p, dims = _sheet(tmp_path)
    dims[1].update(value="96", nts=True)
    r = _run(tmp_path, image=p, dimensions=dims)
    assert _ok(r, "readings_fit_the_drawing") and "90" in json.dumps(r["not_checked"])


def test_pdf_page(tmp_path):
    pytest.importorskip("pypdfium2")
    from PIL import Image
    p, dims = _sheet(tmp_path)
    q = str(tmp_path / "s.pdf")
    Image.open(p).convert("RGB").save(q, resolution=300)
    r = _run(tmp_path, image=q, dimensions=dims)
    assert _ok(r, "readings_fit_the_drawing", "one_scale_per_view"), r["checks"]


@pytest.mark.parametrize("job, says", [({}, "image"), ({"image": "nowhere.png"}, "not found"), ({"image": "S", "dims": []}, "unknown keys"), ({"image": "S", "ignore": {"s99": "x"}}, "do not exist"), ({"image": "S", "ignore": {"s1": " "}}, "reason")])
def test_bad_jobs(tmp_path, job, says):
    job = {k: _sheet(tmp_path)[0] if v == "S" else v for k, v in job.items()}
    with pytest.raises(BadJob, match=says):
        _run(tmp_path, **job)
